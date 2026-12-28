"""Trả tiền bằng Telegram Stars: gửi hoá đơn, trả lời Telegram trước khi trừ sao, ghi tiền, trả sao lại cho khách."""

from __future__ import annotations

import asyncio
import logging
import re

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, LabeledPrice
from telegram.error import BadRequest, TelegramError

from .catalog import money
from .texts import t

log = logging.getLogger(__name__)
CURRENCY = "XTR"


def star_price(amount, rate):
    """Số sao cho một số tiền, làm tròn lên hàng chục."""
    return max(10, -(-int(amount) // (int(rate) * 10)) * 10)


def star_text(stars, lang="vi"):
    return f"{stars:,}".replace(",", ".") if lang == "vi" else f"{stars:,}"


def read_payload(text):
    """'mr:1001:5000000' -> (1001, 5000000); None nếu không phải hoá đơn của bot."""
    m = re.fullmatch(r"mr:(\d{1,12}):(\d{1,12})", text or "", re.A)
    return (int(m[1]), int(m[2])) if m else None


class Stars:
    async def send_invoice(self, update, order, lang):
        """Thay màn hình chọn cách trả bằng hoá đơn của Telegram."""
        stars = star_price(order.left, self.cfg.stars_rate)
        keys = [
            [InlineKeyboardButton(t(lang, "stars_pay", n=star_text(stars, lang)), pay=True)],
            [InlineKeyboardButton(t(lang, "back"), callback_data=f"o:{order.id}")],
        ]
        try:
            await self.app.bot.send_invoice(
                update.effective_chat.id,
                title=t(lang, "stars_title", id=order.id),
                description=t(lang, "stars_what", name=self.name(order, lang), price=money(order.left))[:255],
                payload=f"mr:{order.id}:{order.left}",
                currency=CURRENCY,
                prices=[LabeledPrice(t(lang, "stars_title", id=order.id), stars)],
                provider_token="",
                reply_markup=InlineKeyboardMarkup(keys),
            )
        except BadRequest as exc:
            log.error("Telegram không nhận hoá đơn %s sao: %s", stars, exc)
            text, buttons = self.offer(order, lang, without="stars")
            return await self.show(update, t(lang, "stars_refused", n=star_text(stars, lang)) + "\n\n" + text, buttons)
        try:
            await update.callback_query.message.delete()
        except TelegramError:
            pass

    async def pre_checkout(self, update, ctx):
        """Telegram hỏi trước khi trừ sao, phải trả lời trong 10 giây."""
        query, lang = update.pre_checkout_query, self.lang(update)
        if self.cfg.test:
            return await query.answer(ok=False, error_message="Bot đang thử, không trừ sao. / Test mode, no Stars were taken.")
        paying = read_payload(query.invoice_payload)
        ok = (
            paying
            and query.currency == CURRENCY
            and self.cfg.stars_rate
            and query.total_amount == star_price(paying[1], self.cfg.stars_rate)
            and self.store.can_star(paying[0], query.from_user.id, paying[1])
        )
        await query.answer(ok=bool(ok), error_message=None if ok else t(lang, "stars_old"))

    async def star_payment(self, update, ctx):
        """Sao đã bị trừ: ghi vào đơn, hoặc trả lại nếu đơn không còn cần."""
        paid, uid, lang = update.message.successful_payment, update.effective_user.id, self.lang(update)
        paying = read_payload(paid.invoice_payload)
        if not paying:
            return log.error("nhận %s %s với nội dung lạ: %s", paid.total_amount, paid.currency, paid.invoice_payload)
        for wait in (1, 3, 0):
            try:
                result = self.store.star_paid(paid.telegram_payment_charge_id, paying[0], uid, paid.total_amount, paying[1])
                break
            except Exception:
                log.exception("chưa ghi được sao của đơn %s", paying[0])
                await asyncio.sleep(wait)
        else:  # vòng sau bot hỏi lại Telegram các khoản sao đã thu và ghi bù
            self.errors += 1
            self.star_checked = 0.0
            return await self.show(update, t(lang, "stars_late", id=paying[0]))
        self.wake.set()
        if result == "back":
            await self.show(update, t(lang, "stars_back", n=star_text(paid.total_amount, lang), id=paying[0]))
            await self.return_unneeded_stars()

    async def return_stars(self, row):
        """Trả sao của một lần thanh toán về tài khoản khách. True nếu đã trả."""
        try:
            await self.app.bot.refund_star_payment(row["user_id"], row["charge"])
        except TelegramError as exc:
            if "ALREADY_REFUNDED" not in str(exc).upper():
                log.error("chưa trả được %s sao của đơn %s: %s", row["stars"], row["order_id"], exc)
                return False
        self.store.star_returned(row["charge"])
        return True

    async def return_unneeded_stars(self):
        for row in self.store.stars_to_return():
            if not await self.return_stars(row) and row["charge"] not in self.star_told:
                self.star_told.add(row["charge"])
                self.store.note(
                    f"⚠️ Chưa trả lại được {star_text(row['stars'])} sao khách trả thừa cho đơn #{row['order_id']}. Bot thử lại mỗi giờ.",
                    row["order_id"],
                )

    async def missed_stars(self):
        """Hỏi Telegram các khoản sao đã thu, ghi bù khoản nào bot bị lỡ (hỏng ổ đĩa, tắt đúng lúc khách trả)."""
        if not self.cfg.stars_rate or self.cfg.test:
            return
        came, returned, skip = [], set(), 0
        try:
            while True:
                page = (await self.app.bot.get_star_transactions(offset=skip, limit=100)).transactions
                for one in page:
                    if one.receiver:
                        returned.add(one.id)
                    elif (paying := read_payload(getattr(one.source, "invoice_payload", ""))) and getattr(one.source, "user", None):
                        came.append((one, paying))
                skip += len(page)
                if len(page) < 100:
                    break
        except TelegramError as exc:
            return log.warning("chưa xem được các khoản sao: %s", type(exc).__name__)
        for one, (oid, amount) in came:
            if one.id in returned or one.id in self.star_told:
                continue
            found = self.store.missed_star(one.id, oid, one.source.user.id, amount)
            if found == "fits":
                log.warning("ghi bù %s sao cho đơn %s", one.amount, oid)
                self.store.star_paid(one.id, oid, one.source.user.id, one.amount, amount)
                self.wake.set()
            elif found == "odd":  # đơn đã đổi: để admin quyết, bot không tự ghi cũng không tự trả lại
                self.star_told.add(one.id)
                self.store.note(f"⚠️ Telegram có thu {star_text(one.amount)} sao cho đơn #{oid} mà bot chưa ghi. Bạn kiểm tra đơn này.", oid)
                self.wake.set()
