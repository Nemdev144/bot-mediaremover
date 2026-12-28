"""Khách gửi link, hai bên nhắn qua lại, admin chốt giá, khách trả tiền là đồng ý."""

from __future__ import annotations

import asyncio
import json
import re
import time
from html import escape

from telegram import InlineKeyboardButton
from telegram.error import TelegramError

from .catalog import FOREVER, PLATFORMS, money, parse_price, plain, type_name
from .links import Found, find_links, recognise
from .opener import identify
from .stars import star_price, star_text
from .store import DONE, MAX_ASKS, QUOTE, UNPAID
from .tap import answer
from .texts import eta, t, warranty

MAX_WORDS = 1500
PRICE = "price"  # việc đang chờ gõ chữ
PROMISE = 30 * 60  # thời gian hứa với khách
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


def parse_quote(text, before=(0, "", 0)):
    """'7tr, 3-10 ngày, BH 30 ngày' -> (7000000, '3-10 ngày', 30). Phần không gõ thì lấy theo `before`; 'không BH' là bỏ bảo hành."""
    # '7tr 3-10 ngày' và '7tr,3 ngày' cũng tách được; '7tr 30' thì không đoán, để admin gõ lại.
    text = re.sub(r"^(\d[\d.,]*\s*(?:triệu|trieu|tr|k|m)\d{0,3})[\s,]+(?=\d)", r"\1, ", text.strip(), flags=re.I)
    parts = re.split(r"\s*[,;|]\s+|\s*[;|]\s*", text)
    none = [p for p in parts if plain(p) in ("khong bh", "khong bao hanh", "bh 0")]
    amount, time_, days = parse_price(", ".join(p for p in parts if p not in none))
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
            return await self.loose_words(update, ctx, uid, text, lang)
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
                if old and words:
                    self.store.ask(order.id, uid, words)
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
        words = t(lang, "sure_drop", id=order.id, price=money(order.amount))
        yes = key(t(lang, "yes_drop"), f"dy:{order.id}:{order.v}")
        await self.show(update, words, [[yes, key(t(lang, "back"), f"o:{order.id}")]])

    async def loose_words(self, update, ctx, uid, text, lang):
        """Khách nhắn chữ mà không bấm nút nào: là trao đổi về đơn đang mở. Không rõ đơn nào thì hỏi, để không trả lời nhầm."""
        orders = self.store.open_of(uid) if text else []
        if not orders:
            return await self.say(update, lang, "no_link")
        if len(text) > MAX_WORDS:
            return await self.show(update, t(lang, "too_long", n=f"{MAX_WORDS:,}".replace(",", ".")))
        order = orders[0] if len(orders) == 1 else self.store.talking(uid)
        if order:
            return await self.deliver(update, order, text, lang, named=len(orders) > 1)
        waiting = ctx.user_data.setdefault("words", [])
        if len(waiting) < 5:
            waiting.append(text)
        await self.show(
            update,
            t(lang, "which"),
            [[key(self.line(o, lang), f"to:{o.id}")] for o in orders[:8]] + [[key(t(lang, "not_order_btn"), "to:0")]],
        )

    async def words_to(self, update, ctx, lang, oid):
        """Khách chọn đơn cho mấy câu vừa nhắn; 0 là chuyện ngoài đơn. Trả về False nếu nút đã cũ."""
        uid, waiting = update.effective_user.id, ctx.user_data.get("words")
        order = self.store.order(oid, uid) if oid else None
        if not waiting or (oid and not order):
            return False
        del ctx.user_data["words"]
        await answer(update.callback_query)
        text = "\n".join(waiting)[:MAX_WORDS]
        if order:
            await self.deliver(update, order, text, lang, named=True)
        else:
            await self.send_feedback(update, ctx, text)
        return True

    async def deliver(self, update, order, text, lang, named):
        """Chuyển lời khách cho admin. Đang trao đổi về một đơn thì chỉ thả một dấu nhận, cho giống trò chuyện."""
        if not self.may_write(order.user_id) or not self.store.ask(order.id, order.user_id, text):
            return await self.say(update, lang, "ask_many")
        self.wake.set()
        if not named and update.message:
            try:
                return await update.message.set_reaction("👌")
            except TelegramError:
                pass
        await self.show(update, t(lang, "ask_sent", id=order.id), [[key(t(lang, "view_btn"), f"o:{order.id}")]])

    def may_write(self, uid):
        """Mỗi khách 40 tin mỗi giờ. Đếm trong bộ nhớ của bot, nên /cancel hay xoá dữ liệu không làm đếm lại từ đầu."""
        now = time.time()
        sent = [at for at in self.written.get(uid, []) if now - at < 3600]
        self.written = {k: v for k, v in self.written.items() if now - v[-1] < 3600}
        if len(sent) >= MAX_ASKS:
            return False
        self.written[uid] = [*sent, now]
        return True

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
        """Đang trao đổi: khách cứ nhắn vào khung chat."""
        text = t(lang, "got_link", id=order.id, link=self.short_link(order)) + "\n\n" + t(lang, "talk_here")
        await self.show(update, note + text, [[key(t(lang, "drop_btn"), f"d:{order.id}"), key(t(lang, "home_btn"), "h")]])

    def offer(self, order, lang, title="offer", without=""):
        """(chữ, nút) của giá đã chốt: xem điều kiện và chọn cách trả trên cùng một màn hình."""
        i = order.id
        text = t(lang, title, id=i, price=money(order.amount), link=self.short_link(order))
        terms = [t(lang, "takes", eta=escape(eta(lang, order.eta)))] if order.eta else []
        terms += [warranty(lang, order.days).strip()] if order.days else []
        text += ("\n" + " · ".join(terms) if terms else "") + t(lang, "promise")
        if order.paid:
            text += "\n" + t(lang, "paid_part", paid=money(order.paid), price=money(order.amount)) + t(lang, "left", left=money(order.left))
        stars = star_text(star_price(order.left, self.cfg.stars_rate), lang) if self.cfg.stars_rate else ""
        buttons = [[key(t(lang, w + "_btn", n=stars), f"m:{i}:{w}") for w in self.ways() if w != without]]
        if self.cfg.test:
            text = TEST_LINE + text
            buttons.append(self.fake_money(order))
        stop = key(t(lang, "stop_btn"), f"x:{i}") if order.paid else key(t(lang, "drop_btn"), f"d:{i}")
        return text, [*filter(None, buttons), [key(t(lang, "talk_btn"), f"q:{i}"), stop]]

    # ----- admin

    def suggestions(self, order):
        """Giá gợi ý từ bảng giá, theo các dạng mà link có thể là."""
        prices = self.store.prices()
        return [(k, prices[order.platform, k]) for k in order.may if (order.platform, k) in prices]

    async def ask_price(self, update, ctx, order):
        ctx.user_data["typing"] = {"do": PRICE, "id": order.id, "v": order.v}
        before = f"\nPhần không gõ sẽ giữ như cũ: {escape(offer_line(*self.last_offer(order)))}" if any(self.last_offer(order)) else ""
        found = self.suggestions(order) if not order.amount else []
        ready = [
            [
                key(
                    ((f"{type_name(order.platform, k)}: " if len(found) > 1 else "Chốt ") + offer_line(*price))[:64],
                    f"A:sug:{order.id}:{order.v}:{k}",
                )
            ]
            for k, price in found
        ]
        await self.show_new(
            update,
            f"🤝 <b>Chốt đơn #{order.id}</b>\nGửi giá, thời gian và bảo hành, ví dụ:\n<code>7tr, 3-10 ngày, BH 30 ngày</code>{before}\n\n"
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
            offer = parse_quote(text, self.last_offer(order))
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
        await self.show(
            update,
            f"✅ Đã gửi khách giá chốt đơn #{order.id}: <b>{escape(offer_line(*offer))}</b>\nKhách trả tiền xong là bot báo bạn.",
            [[key("🧾 Mở đơn", f"A:v:{order.id}"), key("💬 Đang trao đổi", "A:list:quote:0")]],
        )

    def sug(self, oid, v, platform_key, who):
        order = self.store.order(oid)
        price = dict(self.suggestions(order)).get(platform_key)
        return self.store.quote(oid, v, *price, who, key=platform_key) if price else None

    # ----- tin nhắn gửi đi

    def deal_notice(self, kind, order, data):
        """(chữ, nút) cho một thông báo; None nếu tới lúc gửi thì không còn cần nữa."""
        if kind == "admin_slow":
            waiting = [o for o in map(self.store.order, json.loads(data)) if o and o.asked]
            if not waiting:
                return None
            return (
                f"⏰ <b>{len(waiting)} đơn có khách đang chờ trả lời</b>\nKhách được hẹn trả lời trong {PROMISE // 60} phút.",
                [[key(self.line(o), f"A:v:{o.id}")] for o in waiting[:8]],
            )
        if kind == "admin_quote":
            return self.card(order, "🔔 Link mới") if order.state == QUOTE else None
        if kind == "admin_drop":
            return self.card(order, "✖️ Khách không làm nữa") if order.state not in (QUOTE, *UNPAID) else None
        lang = self.store.user(order.user_id)["lang"]
        if kind == "user_denied":
            return t(lang, kind, id=order.id), [[key(t(lang, "human_btn"), "f"), key(t(lang, "home_btn"), "h")]]
        return self.offer(order, lang) if order.state in UNPAID and not order.claimed else None

    def slow(self):
        """Nhắc admin cả ngày lẫn đêm: khách được hẹn hỗ trợ 24/7."""
        self.store.slow_quotes(120 if self.cfg.test else SLOW_REPLY)


DEAL_KINDS = {"admin_quote", "admin_slow", "admin_drop", "user_quote", "user_denied"}
