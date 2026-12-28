"""Chăm khách trong từng đơn: trao đổi, báo xong, đánh giá, nhắc thanh toán."""

from __future__ import annotations

import json
import logging
import time
from html import escape
from urllib.parse import urlsplit

from telegram import InlineKeyboardButton

from .catalog import money
from .deal import MAX_WORDS, PRICE
from .links import find_links
from .store import DONE, DRAFT, QUOTE, REFUND, WAIT
from .tap import answer
from .texts import t, warranty_until

REMIND_AFTER = 3 * 3600
LATE_REFUND = 8 * 3600
DUE_SOON = 24 * 3600
REMIND_HOURS = range(8, 21)  # giờ Việt Nam
# Việc đang chờ người dùng gõ chữ; các việc nhập giá của admin nằm ở bot.py.
ASK, RATE, REPLY, SAY, GIVE = "ask", "rate", "reply", "say", "give"


def short(text, limit=200):
    """Gọn trong một dòng, để chữ của khách không giả được thành dòng của bot trên thẻ đơn."""
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit] + "…"


def web_link(link):
    """Link dùng được cho nút bấm; Telegram từ chối cả tin nhắn nếu địa chỉ trong nút không hợp lệ."""
    try:
        parts = urlsplit(link)
        return parts.scheme in ("http", "https") and "." in (parts.hostname or "") and link.isascii() and len(link) <= 1000
    except ValueError:
        return False


def key(text, data):
    return InlineKeyboardButton(text, callback_data=data)


log = logging.getLogger(__name__)


class Care:
    tidied = 0.0

    # ----- phần thêm vào màn hình đơn

    def timeline(self, order, lang):
        lines = []
        for e in self.store.events(order.id, ("new", "doing", "done", "ok", "refund", "refunded"), 6):
            lines.append(f"🕐 {time.strftime('%H:%M %d/%m', time.gmtime(e['at'] + 7 * 3600))} · {t(lang, 'ev_' + e['kind'])}")
        return "\n\n" + "\n".join(lines) if lines else ""

    def talk(self, order):
        """Mấy câu trao đổi gần nhất, cho admin; câu khách vừa nhắn được in đậm."""
        found, lines = self.store.events(order.id, ("ask", "reply", "again", "quote"), 7), []
        for n, e in enumerate(found, 1):
            if e["kind"] == "quote":
                lines.append(f"🤝 Bạn chốt {money(int(e['text']))}")
                continue
            mine, last = e["kind"] == "reply", n == len(found)
            words = escape(short(e["text"], MAX_WORDS if last else 200))
            lines.append(f"Bạn: {words}" if mine else f"<b>Khách: {words}</b>" if last else f"Khách: {words}")
        stars = self.store.rating(order.id)
        lines += ["✅ Khách đã xác nhận gỡ xong"] if self.store.confirmed(order.id) else []
        lines += [f"⭐ Khách chấm {stars}/5"] if stars else []
        return ["", *lines] if lines else []

    def unanswered(self, order, words):
        """Mọi câu khách nhắn từ lần admin trả lời gần nhất, vì thẻ mới thay thẻ cũ."""
        said = []
        for e in self.store.events(order.id, ("ask", "reply", "quote"), 8):
            said = [] if e["kind"] != "ask" else [*said, e["text"]]
        said = said or [words]
        return "\n".join(f"“{escape(short(x, MAX_WORDS if n == len(said) else 250))}”" for n, x in enumerate(said, 1))

    def ask_button(self, order, lang):
        return key(t(lang, "ask_btn"), f"q:{order.id}")

    # ----- khách bấm nút

    async def care_button(self, update, ctx, lang, act, arg, order):
        """Trả về False nếu nút đã cũ."""
        query, uid = update.callback_query, update.effective_user.id
        if act == "q":
            if order.state == DRAFT:
                return False
            await answer(query)
            ctx.user_data["typing"] = {"do": ASK, "id": order.id}
            await self.show_new(update, t(lang, "ask_how", id=order.id), [[key(t(lang, "back"), f"o:{order.id}")]])
        elif act == "g":
            if not self.store.again(order.id, uid):
                return False
            await answer(query)
            self.wake.set()
            await self.show_new(update, t(lang, "again_sent", id=order.id), [[self.ask_button(order, lang)]])
        elif act == "y":
            order = self.store.confirm(order.id, uid)
            if not order:
                return False
            await answer(query)
            cover = warranty_until(lang, order).strip()
            text = t(lang, "thanks") + ("\n\n" + cover + "\n" + t(lang, "if_back") if cover else "")
            rated = self.store.rating(order.id)
            stars = [] if rated else [[key(f"{n} ⭐", f"s:{order.id}:{n}") for n in range(1, 6)]]
            await self.show_new(update, text + ("" if rated else t(lang, "rate_ask")), [*stars, [key(t(lang, "home_btn"), "h")]])
        elif act == "s":
            stars = int(arg[1]) if len(arg) > 1 and arg[1] in ("1", "2", "3", "4", "5") else 0
            if not stars or not self.store.rate(order.id, uid, stars):
                return False
            await answer(query)
            self.wake.set()
            ctx.user_data["typing"] = {"do": RATE, "id": order.id}
            await self.show(update, t(lang, "rate_thanks", stars="⭐" * stars), [[key(t(lang, "skip"), "h")]])
        return True

    async def mute(self, update, lang, on):
        self.store.mute(update.effective_user.id, on)
        await answer(update.callback_query)
        await self.show(
            update, t(lang, "muted" if on else "unmuted"), [[key(t(lang, "unmute_btn" if on else "home_btn"), "mu:0" if on else "h")]]
        )

    # ----- khách hoặc admin gõ chữ

    async def care_text(self, update, ctx, text, lang):
        """Trả về True nếu chữ này thuộc một việc đang chờ."""
        task = ctx.user_data.get("typing")
        if not isinstance(task, dict):
            return False
        ctx.user_data.pop("typing")
        do, oid, uid = task["do"], task["id"], update.effective_user.id
        if do == PRICE:
            if self.is_admin(update):
                await self.price_text(update, ctx, task, text)
            return True
        if do == RATE and find_links(text):
            return False  # khách bỏ qua phần góp ý và gửi luôn link mới
        if len(text) > MAX_WORDS:
            ctx.user_data["typing"] = task
            await self.show(update, t(lang, "too_long", n=f"{MAX_WORDS:,}".replace(",", ".")))
            return True
        if do == ASK:
            await self.deliver(update, self.store.order(oid, uid), text, lang, named=True)
        elif do == RATE:
            order = self.store.rate_words(oid, uid, text)
            self.wake.set()
            await self.show(update, t(lang, "rate_sent" if order else "old"), [[key(t(lang, "home_btn"), "h")]])
        elif do == GIVE and self.is_admin(update):
            number = text.strip().lstrip("#")
            to = int(number) if number.isascii() and number.isdigit() and len(number) < 12 else 0
            if self.store.assign(oid, to, uid):
                self.wake.set()
                await self.admin_order(update, to, "✅ Đã cộng tiền vào đơn")
            else:
                await self.show(
                    update,
                    "Chưa gắn được: không có đơn này, đơn chưa có giá, hoặc khoản này đã gắn rồi. Đơn chưa có giá thì chốt giá trước.",
                )
        elif do == SAY and self.is_admin(update):
            ok = self.store.say_to(oid, text)
            self.wake.set()
            await self.show(update, "✅ Đã gửi cho khách." if ok else "Khách này không còn trong bot hoặc đang bị chặn.")
        elif self.is_admin(update):
            await self.reply_to(update, oid, text)
        return True

    async def reply_to(self, update, oid, text):
        order = self.store.reply(oid, update.effective_user.id, text)
        self.wake.set()
        await self.show(update, f"✅ Đã gửi khách, đơn #{oid}." if order else "Không có đơn này.", [[key("🧾 Mở đơn", f"A:v:{oid}")]])

    # ----- admin bấm nút

    async def care_admin(self, update, ctx, oid):
        query = update.callback_query
        await answer(query)
        ctx.user_data["typing"] = {"do": REPLY, "id": oid}
        await self.show_new(update, f"✍️ Viết cho khách của đơn #{oid}. Gõ /cancel để bỏ.", [[key("‹ Quay lại", f"A:v:{oid}")]])

    # ----- tin nhắn gửi đi

    def care_notice(self, kind, order, data):
        """(chữ, nút) cho một thông báo; None nếu tới lúc gửi thì không còn cần nữa."""
        i = order.id
        if kind.startswith("admin_"):
            user = self.store.user(order.user_id)
            head = f"👤 {escape(short(user['name'] or 'Khách', 60))} · {self.name(order)}\n\n"
            if kind == "admin_ask":
                if order.state == QUOTE:
                    return self.card(order)
                text = f"💬 <b>Khách hỏi đơn #{i} · {self.state(order)[2:].strip()}</b>\n\n{self.unanswered(order, data)}\n\n"
                text += f"🔗 {escape(short(order.link, 300)) or '(đã xoá)'}\n👤 {self.who(order)}"
            elif kind == "admin_late":
                text = f"⏰ <b>Đơn #{i}: khách chờ hoàn tiền đã hơn {LATE_REFUND // 3600} giờ</b>\n{head}Cần hoàn <b>{money(order.owed)}</b>. Trả rồi thì mở đơn, bấm “Đã hoàn tiền”."
            elif kind == "admin_again":
                text = f"⚠️ <b>Đơn #{i}: khách báo nội dung vẫn còn hoặc hiện lại</b>\n{head}{warranty_until('vi', order).lstrip()}\n🔗 {escape(short(order.link, 1000))}"
            else:
                stars, words = json.loads(data)
                text = f"{'⚠️' if stars <= 3 else '⭐'} <b>Đơn #{i} được {stars} ⭐</b>\n{head}{escape(words)}"
            return text, [[key("↩️ Trả lời", f"A:reply:{i}"), key("🧾 Mở đơn", f"A:v:{i}")]]
        lang = self.store.user(order.user_id)["lang"]
        view = key(t(lang, "view_btn"), f"o:{i}")
        if kind == "user_reply":
            if [o.id for o in self.store.open_of(order.user_id)] == [i]:  # chỉ có một đơn đang mở: khách nhắn thẳng vào khung chat
                return "💬 " + escape(data), []
            return t(lang, kind, id=i, words=escape(data)), [[key(t(lang, "answer_btn"), f"q:{i}"), view]]
        if kind == "user_failed":
            return (
                None
                if order.state != REFUND
                else (
                    t(lang, kind, id=i, paid=money(order.owed), payout=self.payout(order, lang)),
                    [[self.refund_button(order, lang)], [view]],
                )
            )
        if kind == "user_done":
            check = [[InlineKeyboardButton(t(lang, "check_btn"), url=order.link)]] if web_link(order.link) else []
            cover = warranty_until(lang, order)
            cover = "\n" + cover if cover else ""
            return t(lang, kind, id=i, name=self.name(order, lang), warranty=cover), [
                *check,
                [key(t(lang, "gone_btn"), f"y:{i}"), key(t(lang, "again_btn"), f"g:{i}")],
            ]
        if kind == "user_rate":
            return None if order.state != DONE else (t(lang, kind, id=i), [[key(f"{n} ⭐", f"s:{i}:{n}") for n in range(1, 6)]])
        if order.state != WAIT or order.paid or order.claimed:  # user_remind
            return None
        text, buttons = self.offer(order, lang, "user_remind")
        return text, [*buttons, [key(t(lang, "mute_btn"), "mu:1")]]

    def remind(self):
        """Nhắc đơn chưa trả, mỗi đơn một lần. Khi thử thì nhắc sau một phút cho dễ xem."""
        if self.cfg.test:
            self.store.remind(60)
        elif time.gmtime(time.time() + 7 * 3600).tm_hour in REMIND_HOURS:
            self.store.remind(REMIND_AFTER)

    def tidy(self):
        """Mỗi giờ một lần: báo đơn hoàn tiền sắp trễ và dọn dữ liệu quá hạn. Trả về True nếu vừa chạy."""
        if time.time() - self.tidied < 3600:
            return False
        self.tidied = time.time()
        self.store.late_refunds(LATE_REFUND)
        for order in self.store.todo(500):
            end = self.deadline(order)
            if end and end - time.time() < DUE_SOON:
                self.store.once(order.id, "due", self.work_start(order), "admin_due")
        if count := self.store.clean():
            log.info("đã xoá dữ liệu quá hạn của %s đơn", count)
        return True

    async def wipe(self, update, lang, sure):
        if not sure:
            return await self.show(update, t(lang, "wipe_ask"), [[key(t(lang, "wipe_yes"), "w:1")], [key(t(lang, "back"), "po")]])
        left = self.store.forget(update.effective_user.id)
        await self.show(update, t(lang, "wipe_left", n=left) if left else t(lang, "wipe_done"), [[key(t(lang, "home_btn"), "h")]])


CARE_KINDS = {
    "admin_ask", "admin_again", "admin_rate", "admin_late", "user_reply", "user_failed", "user_done", "user_rate", "user_remind",
}  # fmt: skip
