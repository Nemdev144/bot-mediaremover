"""Khách gửi link, admin gửi một giá cố định, khách trả tiền là đồng ý, không thì thôi."""

from __future__ import annotations

import asyncio
import json
import re
import time
from html import escape

from telegram import InlineKeyboardButton

from .catalog import DOLLARS, FOREVER, PLATFORMS, money, parse_price, plain, type_name
from .links import Found, find_links, recognise
from .opener import identify
from .stars import star_price, star_text
from .store import CHECK, DONE, QUOTE, UNPAID
from .texts import eta, t, warranty

MAX_WORDS = 1500
PRICE = "price"  # việc đang chờ gõ chữ
SLOW_REPLY = 15 * 60  # nhắc admin khi còn kịp
MAX_LINKS = 10
LOOK_TIME = 8
TEST_LINE = "🧪 <b>CHẾ ĐỘ THỬ, KHÔNG CHUYỂN TIỀN</b>\n\n"
LOW_PRICE = 100_000  # dưới mức này thì hỏi lại, phòng khi admin gõ thiếu số 0


def key(text, data):
    return InlineKeyboardButton(text, callback_data=data)


def offer_line(amount, time_, days):
    cover = "BH vĩnh viễn" if days >= FOREVER else f"BH {days} ngày" if days else ""
    return " · ".join(filter(None, (money(amount), time_, cover)))


def parse_quote(text, before=(0, "", 0), rate=0):
    """'7tr, 3-10 ngày, BH 30 ngày' -> (7000000, '3-10 ngày', 30). Phần không gõ thì lấy theo `before`; 'không BH' là bỏ bảo hành."""
    # '7tr 3-10 ngày' và '7tr,3 ngày' cũng tách được; '7tr 30' thì không đoán, để admin gõ lại.
    text = re.sub(r"^(\d[\d.,]*\s*(?:triệu|trieu|tr|k|m)\d{0,3})[\s,]+(?=\d)", r"\1, ", text.strip(), flags=re.I)
    text = re.sub(rf"^({DOLLARS})[\s,]+(?=\d)", r"\1, ", text, flags=re.I)  # '200$ 3-10 ngày'
    parts = re.split(r"\s*[,;|]\s+|\s*[;|]\s*", text)
    none = [p for p in parts if plain(p) in ("khong bh", "khong bao hanh", "bh 0")]
    amount, time_, days = parse_price(", ".join(p for p in parts if p not in none), rate)
    if amount is None or (time_ and not re.search(r"[^\W\d_]", time_)):
        raise ValueError(text)
    given = none or any(re.match(r"(bh|bao hanh)(?=\s|\d|$)", plain(p)) for p in parts)
    return amount, time_ or before[1], days if given else before[2]


class Deal:
    # ----- khách gửi link

    async def on_link(self, update, ctx, text, lang):
        """Mỗi link là một đơn chờ báo giá; phần chữ viết kèm được chuyển cho admin."""
        uid, links = update.effective_user.id, find_links(text)
        if not links:
            return await self.say(update, lang, "no_link")
        words = text
        for link in links:
            words = words.replace(link, " ")
        words = " ".join(words.split())
        words = words if len(re.sub(r"\W", "", words)) >= 3 else ""
        if self.busy.get(uid, 0) >= 5 or not self.store.room(uid):
            return await self.say(update, lang, "many")
        self.busy[uid] = self.busy.get(uid, 0) + 1
        try:
            async with self.locks.setdefault(uid, asyncio.Lock()):  # mỗi khách tra từng tin một, không chiếm hết chỗ của người khác
                if not self.store.room(uid):
                    return await self.say(update, lang, "many")
                await update.effective_chat.send_action("typing")
                await self.take_links(update, uid, links, words, lang)
        finally:
            self.busy[uid] -= 1
            if not self.busy[uid]:
                del self.busy[uid]
                self.locks.pop(uid, None)

    async def look(self, link):
        """Nhận dạng một link, chậm quá thì thôi: admin vẫn là người xem link."""
        try:
            return await asyncio.wait_for(identify(link, self.web), LOOK_TIME)
        except asyncio.TimeoutError:
            return recognise(link)

    async def take_links(self, update, uid, links, words, lang):
        found = await asyncio.gather(*(self.look(x) for x in links[:MAX_LINKS]))
        added, general, many = [], 0, False
        for one in found:
            if not one or one.bad == "general":
                general += 1
                continue
            order, old = self.store.add(uid, self.accept(one), words)
            if order:
                added.append((order, old))
            else:
                many = True
        self.wake.set()
        if not added:
            return await self.say(update, lang, "many" if many else "general" if any(found) else "no_link")
        if len(added) == 1 and len(links) == 1:
            order, old = added[0]
            if order.state == DONE and self.store.can_again(order):
                return await self.covered(update, order, lang)
            return await self.pay(update, order, lang, note=t(lang, "exists") if old else "")
        lines = [t(lang, "got_many", n=len(added)), t(lang, "talk_here")]
        lines += [t(lang, "some_general", n=general)] if general else []
        lines += [t(lang, "too_many_links", n=MAX_LINKS)] if len(links) > MAX_LINKS else []
        lines += [t(lang, "many")] if many else []
        await self.show(
            update, "\n\n".join(lines), [[key(self.line(o, lang), f"o:{o.id}")] for o, _ in added] + [[key(t(lang, "home_btn"), "h")]]
        )

    async def covered(self, update, order, lang):
        """Khách gửi lại link còn bảo hành."""
        day = time.strftime("%d/%m/%Y", time.gmtime(min(order.until, 4e9) + 7 * 3600))
        await self.show(
            update,
            t(lang, "covered_ever" if order.days >= FOREVER else "covered", id=order.id, day=day),
            [
                [key(t(lang, "back_again_btn"), f"g:{order.id}")],
                [key(t(lang, "view_btn"), f"o:{order.id}"), key(t(lang, "home_btn"), "h")],
            ],
        )

    async def ask_drop(self, update, order, lang):
        """Đơn đã có giá thì hỏi lại trước khi huỷ, để bấm nhầm không mất giá."""
        words = t(lang, "sure_drop", id=order.id, price=self.cash(order, order.amount, lang))
        yes = key(t(lang, "yes_drop"), f"dy:{order.id}:{order.v}")
        await self.show(update, words, [[yes, key(t(lang, "back"), f"o:{order.id}")]])

    @staticmethod
    def accept(found: Found):
        """Link lạ hoặc chưa mở được vẫn nhận: admin là người xem và báo giá."""
        found.platform = found.platform or "other"
        if found.platform not in PLATFORMS:
            found.may, found.sure = [], False
            found.note = found.note or ("link rút gọn, bot không mở được" if found.short else found.what or "nền tảng ngoài danh mục")
        return found

    # ----- màn hình của khách

    async def quoting(self, update, order, lang, note=""):
        """Chờ báo giá: có thắc mắc thì khách nhắn thẳng admin."""
        text = t(lang, "got_link", id=order.id, link=self.short_link(order)) + "\n\n" + t(lang, "talk_here")
        await self.show(
            update, note + text, [self.contact(lang, order.id), [key(t(lang, "drop_btn"), f"d:{order.id}"), key(t(lang, "home_btn"), "h")]]
        )

    def offer(self, order, lang, title="offer", without=""):
        """(chữ, nút) của giá đã báo: đồng ý thì chọn cách trả, không thì bấm Không làm."""
        i = order.id
        text = t(lang, title, id=i, price=self.cash(order, order.amount, lang), link=self.short_link(order))
        terms = [t(lang, "takes", eta=escape(eta(lang, order.eta)))] if order.eta else []
        terms += [warranty(lang, order.days).strip()] if order.days else []
        text += ("\n" + " · ".join(terms) if terms else "") + t(lang, "promise")
        if order.paid:
            text += "\n" + t(lang, "paid_part", paid=self.cash(order, order.paid, lang), price=self.cash(order, order.amount, lang))
            text += t(lang, "left", left=self.cash(order, order.left, lang))
        stars = star_text(star_price(order.left, self.cfg.stars_rate), lang) if self.cfg.stars_rate else ""
        ways = [key(t(lang, w + "_btn", n=stars), f"m:{i}:{w}") for w in self.ways(order, lang) if w != without]
        buttons = [ways[n : n + 2] for n in range(0, len(ways), 2)]  # hai nút một hàng để chữ không bị cắt
        if self.cfg.test:
            text = TEST_LINE + text
            buttons.append(self.fake_money(order))
        stop = key(t(lang, "stop_btn"), f"x:{i}") if order.paid else key(t(lang, "no_btn"), f"d:{i}")
        return text, [*filter(None, buttons), [stop, *self.contact(lang, i)]]

    # ----- admin

    def suggestions(self, order):
        """Giá gợi ý từ bảng giá, theo các dạng mà link có thể là."""
        prices = self.store.prices()
        return [(k, prices[order.platform, k]) for k in order.may if (order.platform, k) in prices]

    async def ask_price(self, update, ctx, order):
        ctx.user_data["typing"] = {"do": PRICE, "id": order.id, "v": order.v}
        before = f"\nPhần không gõ sẽ giữ như cũ: {escape(offer_line(*self.last_offer(order)))}" if any(self.last_offer(order)) else ""
        found = self.suggestions(order) if not order.amount else []
        dollar = "\nHoặc giá đô: <code>200$, 3-10 ngày, BH 30 ngày</code>" if self.cfg.usdt_rate else ""
        dollar += "\n🌐 Khách này xem giá bằng USD." if self.foreign(order) else ""
        ready = [
            [
                key(
                    ((f"{type_name(order.platform, k)}: " if len(found) > 1 else "Gửi ") + offer_line(*price))[:64],
                    f"A:sug:{order.id}:{order.v}:{k}",
                )
            ]
            for k, price in found
        ]
        await self.show_new(
            update,
            f"💰 <b>Báo giá đơn #{order.id}</b>\nGõ giá, thời gian và bảo hành, ví dụ:\n<code>7tr, 3-10 ngày, BH 30 ngày</code>{dollar}{before}\n\n"
            "Không bảo hành thì gõ <code>không BH</code>. Gõ /cancel để bỏ.",
            [*ready, [key("‹ Quay lại", f"A:v:{order.id}")]],
        )

    def last_offer(self, order):
        if order.amount:
            return order.amount, order.eta, order.days
        found = self.suggestions(order)
        return found[0][1] if len(found) == 1 else (0, order.eta, order.days)

    async def price_text(self, update, ctx, task, text):
        order = self.store.order(task["id"])
        try:
            offer = parse_quote(text, self.last_offer(order), self.cfg.usdt_rate)
        except ValueError:
            ctx.user_data["typing"] = task
            return await self.show(
                update, "Chưa hiểu giá này. Ví dụ: <code>7tr, 3-10 ngày, BH 30 ngày</code> (thấp nhất 10.000đ). Gõ /cancel để bỏ."
            )
        if offer[0] < LOW_PRICE and task.get("low") != offer[0]:
            ctx.user_data["typing"] = {**task, "low": offer[0]}
            return await self.show(
                update, f"⚠️ Giá <b>{money(offer[0])}</b> thấp bất thường, chưa gửi cho khách. Đúng thì gửi lại y như vậy."
            )
        done = self.store.quote(order.id, task["v"], *offer, update.effective_user.id)
        self.wake.set()
        if not done:
            return await self.admin_order(update, order.id, "⚠️ Đơn vừa thay đổi, giá chưa gửi")
        await self.refresh_cards(order.id)
        await self.show(
            update,
            f"✅ Đã gửi giá đơn #{order.id}: <b>{escape(offer_line(*offer))}</b>{self.shown(done)}\nKhách trả tiền hoặc không làm là bot báo bạn.",
            [[key("🧾 Mở đơn", f"A:v:{order.id}"), key("📨 Chờ chốt", "A:list:quote:0")]],
        )

    def sug(self, oid, v, platform_key, who):
        order = self.store.order(oid)
        price = dict(self.suggestions(order)).get(platform_key)
        return self.store.quote(oid, v, *price, who, key=platform_key) if price else None

    # ----- tin nhắn gửi đi

    def deal_notice(self, kind, order, data):
        """(chữ, nút) cho một thông báo; None nếu tới lúc gửi thì không còn cần nữa."""
        if kind == "admin_slow":
            waiting = [o for o in map(self.store.order, json.loads(data)) if o and (o.asked or o.state == CHECK)]
            if not waiting:
                return None
            return (
                f"⏰ <b>{len(waiting)} đơn có khách đang chờ</b>\nChờ báo giá, chờ xác nhận tiền hoặc chờ trả lời.",
                [[key(self.line(o), f"A:v:{o.id}")] for o in waiting[:8]],
            )
        if kind == "admin_quote":
            return self.card(order, "🔔 Link mới") if order.state == QUOTE else None
        if kind == "admin_drop":
            return (
                self.card(order, "✖️ Khách không đồng ý giá" if order.amount else "✖️ Khách không làm nữa")
                if order.state not in (QUOTE, *UNPAID)
                else None
            )
        lang = self.store.user(order.user_id)["lang"]
        if kind == "user_denied":
            return t(lang, kind, id=order.id), [[*self.contact(lang, order.id), key(t(lang, "home_btn"), "h")]]
        return self.offer(order, lang) if order.state in UNPAID and not order.claimed else None

    def slow(self):
        """Nhắc admin cả ngày lẫn đêm: khách được hẹn hỗ trợ 24/7."""
        self.store.slow_quotes(120 if self.cfg.test else SLOW_REPLY)


DEAL_KINDS = {"admin_quote", "admin_slow", "admin_drop", "user_quote", "user_denied"}
