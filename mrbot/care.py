"""Chăm khách trong từng đơn: hỏi đáp, cập nhật tiến độ, báo xong, đánh giá, nhắc thanh toán."""

from __future__ import annotations

import json
import logging
import time
from html import escape
from urllib.parse import urlsplit

from telegram import InlineKeyboardButton

from .catalog import money
from .links import find_links
from .store import DONE, DRAFT, REFUND, WAIT
from .texts import UPDATES, t, warranty_until

MAX_WORDS = 1500
REMIND_AFTER = 3 * 3600
LATE_REFUND = 8 * 3600  # khách được hứa 12 giờ, báo admin trước đó
REMIND_HOURS = range(8, 21)  # giờ Việt Nam
# Việc đang chờ người dùng gõ chữ; các việc nhập giá của admin nằm ở bot.py.
ASK, RATE, REPLY, UPDATE, SAY = "ask", "rate", "reply", "update", "say"


def short(text, limit=200):
    return text if len(text) <= limit else text[:limit] + "…"


def update_text(lang, text):
    """Câu có sẵn được lưu bằng mã '#0' để mỗi khách đọc bằng ngôn ngữ của mình."""
    if text.startswith("#") and text[1:].isdigit() and int(text[1:]) < len(UPDATES):
        return UPDATES[int(text[1:])][0 if lang == "vi" else 1]
    return text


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
        for e in self.store.events(order.id, ("new", "doing", "update", "done", "ok", "refund", "refunded"), 6):
            words = escape(short(update_text(lang, e["text"]))) if e["kind"] == "update" else t(lang, "ev_" + e["kind"])
            lines.append(f"🕐 {time.strftime('%H:%M %d/%m', time.gmtime(e['at'] + 7 * 3600))} · {words}")
        return "\n\n" + "\n".join(lines) if lines else ""

    def talk(self, order):
        """Mấy câu trao đổi gần nhất, cho admin."""
        who = {"ask": "Khách", "reply": "Admin", "update": "Cập nhật", "again": "Khách"}
        lines = [f"{who[e['kind']]}: {escape(short(update_text('vi', e['text'])))}" for e in self.store.events(order.id, tuple(who), 4)]
        stars = self.store.rating(order.id)
        lines += ["✅ Khách đã xác nhận gỡ xong"] if self.store.confirmed(order.id) else []
        return (["\n💬 <b>Trao đổi</b>", *lines] if lines else []) + ([f"\n⭐ Khách chấm {stars}/5"] if stars else [])

    def ask_button(self, order, lang):
        return key(t(lang, "ask_btn"), f"q:{order.id}")

    # ----- khách bấm nút

    async def care_button(self, update, ctx, lang, act, arg, order):
        """Trả về False nếu nút đã cũ."""
        query, uid = update.callback_query, update.effective_user.id
        if act == "q":
            if order.state == DRAFT:
                return False
            await query.answer()
            ctx.user_data["typing"] = {"do": ASK, "id": order.id}
            await self.show_new(update, t(lang, "ask_how", id=order.id), [[key(t(lang, "back"), f"o:{order.id}")]])
        elif act == "g":
            if not self.store.again(order.id, uid):
                return False
            await query.answer()
            self.wake.set()
            await self.show_new(update, t(lang, "again_sent", id=order.id), [[self.ask_button(order, lang)]])
        elif act == "y":
            order = self.store.confirm(order.id, uid)
            if not order:
                return False
            await query.answer()
            cover = warranty_until(lang, order).strip()
            text = t(lang, "thanks") + ("\n\n" + cover + "\n" + t(lang, "if_back") if cover else "")
            rated = self.store.rating(order.id)
            stars = [] if rated else [[key(f"{n} ⭐", f"s:{order.id}:{n}") for n in range(1, 6)]]
            await self.show_new(update, text + ("" if rated else t(lang, "rate_ask")), [*stars, [key(t(lang, "home_btn"), "h")]])
        elif act == "s":
            stars = int(arg[1]) if len(arg) > 1 and arg[1] in ("1", "2", "3", "4", "5") else 0
            if not stars or not self.store.rate(order.id, uid, stars):
                return False
            await query.answer()
            self.wake.set()
            ctx.user_data["typing"] = {"do": RATE, "id": order.id}
            await self.show(update, t(lang, "rate_thanks", stars="⭐" * stars), [[key(t(lang, "skip"), "h")]])
        return True

    async def mute(self, update, lang, on):
        self.store.mute(update.effective_user.id, on)
        await update.callback_query.answer()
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
        if do == RATE and find_links(text):
            return False  # khách bỏ qua phần góp ý và gửi luôn link mới
        if len(text) > MAX_WORDS:
            ctx.user_data["typing"] = task
            await self.show(update, t(lang, "too_long", n=f"{MAX_WORDS:,}".replace(",", ".")))
            return True
        if do in (ASK, RATE):
            order = self.store.ask(oid, uid, text) if do == ASK else self.store.rate_words(oid, uid, text)
            self.wake.set()
            await self.show(
                update,
                t(lang, ("ask_sent" if do == ASK else "rate_sent") if order else "ask_many"),
                [[key(t(lang, "view_btn"), f"o:{oid}"), key(t(lang, "home_btn"), "h")]],
            )
        elif do == SAY and self.is_admin(update):
            ok = self.store.say_to(oid, text)
            self.wake.set()
            await self.show(update, "✅ Đã gửi cho khách." if ok else "Khách này không còn trong bot hoặc đang bị chặn.")
        elif self.is_admin(update):
            order = self.store.reply(oid, uid, text) if do == REPLY else self.store.progress(oid, uid, text)
            self.wake.set()
            note = "✅ Đã gửi cho khách." if order else "Đơn đã đổi trạng thái, chưa gửi."
            await self.show(update, note, [[key("🧾 Mở đơn", f"A:v:{oid}")]])
        return True

    # ----- admin bấm nút

    async def care_admin(self, update, ctx, act, oid, arg):
        query, who = update.callback_query, update.effective_user.id
        back = [key("‹ Quay lại", f"A:v:{oid}")]
        if act in ("reply", "upw"):
            await query.answer()
            ctx.user_data["typing"] = {"do": REPLY if act == "reply" else UPDATE, "id": oid}
            what = "câu trả lời" if act == "reply" else "nội dung cập nhật"
            return await self.show_new(update, f"✍️ Viết {what} cho khách của đơn #{oid}. Gõ /cancel để bỏ.", [back])
        if act == "up":
            await query.answer()
            presets = [[key(vi, f"A:upd:{oid}:{i}")] for i, (vi, _) in enumerate(UPDATES)]
            text = f"🔔 <b>Báo tiến độ đơn #{oid}</b>\nBấm một câu là gửi ngay cho khách, hoặc tự viết:"
            return await self.show(update, text, [*presets, [key("✍️ Tự viết", f"A:upw:{oid}")], back])
        ok = act == "upd" and arg[1].isdigit() and int(arg[1]) < len(UPDATES) and self.store.progress(oid, who, "#" + arg[1])
        await query.answer("Đã gửi cho khách." if ok else "Chưa gửi: câu này vừa gửi rồi, hoặc đơn đã đổi trạng thái.", show_alert=not ok)
        self.wake.set()
        await self.admin_order(update, oid)

    # ----- tin nhắn gửi đi

    def care_notice(self, kind, order, data):
        """(chữ, nút) cho một thông báo; None nếu tới lúc gửi thì không còn cần nữa."""
        i = order.id
        if kind.startswith("admin_"):
            user = self.store.user(order.user_id)
            head = f"👤 {escape(short(user['name'] or 'Khách', 60))} · {self.name(order)}\n\n"
            if kind == "admin_ask":
                text = f"💬 <b>Khách hỏi về đơn #{i}</b>\n{head}{escape(data)}"
            elif kind == "admin_late":
                text = f"⏰ <b>Đơn #{i}: khách chờ hoàn tiền đã hơn {LATE_REFUND // 3600} giờ</b>\n{head}Bot đã hứa hoàn trong 12 giờ. Cần hoàn <b>{money(order.paid)}</b>."
            elif kind == "admin_again":
                text = f"⚠️ <b>Đơn #{i}: khách báo nội dung vẫn còn hoặc hiện lại</b>\n{head}{warranty_until('vi', order).lstrip()}\n🔗 {escape(short(order.link, 1000))}"
            else:
                stars, words = json.loads(data)
                text = f"{'⚠️' if stars <= 3 else '⭐'} <b>Đơn #{i} được {stars} ⭐</b>\n{head}{escape(words)}"
            return text, [[key("↩️ Trả lời", f"A:reply:{i}"), key("🧾 Mở đơn", f"A:v:{i}")]]
        lang = self.store.user(order.user_id)["lang"]
        view, ask = key(t(lang, "view_btn"), f"o:{i}"), self.ask_button(order, lang)
        if kind == "user_reply":
            return t(lang, kind, id=i, words=escape(data)), [[key(t(lang, "answer_btn"), f"q:{i}"), view]]
        if kind == "user_update":
            return t(lang, kind, id=i, words=escape(update_text(lang, data))), [[view, ask]]
        if kind == "user_failed":
            return None if order.state != REFUND else (t(lang, kind, id=i, paid=money(order.paid)), [[ask]])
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
        text = t(lang, "user_remind", id=i, name=self.name(order, lang), price=money(order.amount))
        return text, [[key(t(lang, "pay_btn"), f"m:{i}:"), ask], [key(t(lang, "drop_btn"), f"d:{i}"), key(t(lang, "mute_btn"), "mu:1")]]

    def remind(self):
        """Nhắc đơn chưa trả, mỗi đơn một lần. Khi thử thì nhắc sau một phút cho dễ xem."""
        if self.cfg.test:
            self.store.remind(60)
        elif time.gmtime(time.time() + 7 * 3600).tm_hour in REMIND_HOURS:
            self.store.remind(REMIND_AFTER)

    def tidy(self):
        """Mỗi giờ một lần: báo đơn hoàn tiền sắp trễ và dọn dữ liệu quá hạn."""
        if time.time() - self.tidied >= 3600:
            self.tidied = time.time()
            self.store.late_refunds(LATE_REFUND)
            if count := self.store.clean():
                log.info("đã xoá dữ liệu quá hạn của %s đơn", count)

    async def wipe(self, update, lang, sure):
        if not sure:
            return await self.show(update, t(lang, "wipe_ask"), [[key(t(lang, "wipe_yes"), "w:1")], [key(t(lang, "back"), "po")]])
        left = self.store.forget(update.effective_user.id)
        await self.show(update, t(lang, "wipe_left", n=left) if left else t(lang, "wipe_done"), [[key(t(lang, "home_btn"), "h")]])


CARE_KINDS = {
    "admin_ask", "admin_again", "admin_rate", "admin_late", "user_reply", "user_update", "user_failed", "user_done", "user_rate", "user_remind",
}  # fmt: skip
