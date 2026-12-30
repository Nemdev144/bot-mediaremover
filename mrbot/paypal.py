"""Trả bằng PayPal và USDT qua dịch vụ báo tiền.

PayPal: xin một trang trả tiền cho đơn, tiền vào thì dịch vụ báo về như chuyển khoản.
USDT: xin một số tiền riêng cho đơn để ví dùng chung không lẫn đơn; admin vẫn là người xác nhận tiền.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import time
from decimal import Decimal, InvalidOperation
from html import escape
from urllib.parse import urlsplit

import httpx
from telegram import InlineKeyboardButton

from .catalog import dollars
from .payments import PREFIX, pay_code, usdt_amount
from .store import UNPAID
from .texts import t

log = logging.getLogger(__name__)
PATH, USDT_PATH = "/paypal/checkouts", "/usdt/intents"
MOST = 100_000_000  # một lần trả lớn nhất, bằng đồng


class PaypalError(Exception):
    """Không mở được cách trả này. Nội dung không có khoá hay thông tin khách."""


def good_page(url):
    """Chỉ đưa khách tới đúng trang của PayPal."""
    try:
        parts = urlsplit(str(url or ""))
        host = parts.hostname or ""
    except ValueError:
        return False
    return parts.scheme == "https" and (host == "paypal.com" or host.endswith(".paypal.com"))


async def ask(cfg, client, path, body):
    """Gọi dịch vụ báo tiền, có chữ ký."""
    body = json.dumps(body).encode()
    stamp = str(int(time.time()))
    sign = hmac.new(cfg.hub_secret.encode(), f"{stamp}.".encode() + body, hashlib.sha256).hexdigest()
    headers = {"Content-Type": "application/json", "X-Hub-Bot": "mediaremover", "X-Hub-Timestamp": stamp, "X-Hub-Signature": sign}
    try:
        got = await client.post(cfg.hub_url + path, content=body, headers=headers, timeout=25)
        data = got.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise PaypalError(type(exc).__name__) from None
    if got.status_code != 200 or not isinstance(data, dict):
        raise PaypalError(f"HTTP {got.status_code} {data.get('error', '') if isinstance(data, dict) else ''}".strip())
    return data


async def checkout(cfg, client, oid, amount, back):
    """(địa chỉ trang trả tiền, số USD, có phải tiền thật)."""
    data = await ask(cfg, client, PATH, {"code": pay_code(oid)[len(PREFIX) :], "amount_vnd": amount, "return_url": back})
    if not good_page(data.get("checkout_url")) or data.get("amount_vnd") != amount or not data.get("amount_usd"):
        raise PaypalError("câu trả lời lạ")
    return data["checkout_url"], str(data["amount_usd"]), data.get("mode") == "live"


async def usdt_intent(cfg, client, oid, left, rate=0):
    """(số USDT riêng của đơn, tiền đã tới ví chưa). Mã có cả số tiền, nên giá đổi thì được cấp số mới."""
    want = dollars(left, rate or cfg.usdt_rate)
    body = {"code": f"{oid}-{left}", "usdt": str(want), "network": cfg.usdt_network, "expires_in": 24 * 3600}
    data = await ask(cfg, client, USDT_PATH, body)
    try:
        amount = Decimal(str(data.get("amount")))
        good = amount.is_finite() and want <= amount <= want * Decimal("1.05") + 1
    except InvalidOperation:
        good = False
    if not good or data.get("address") != cfg.usdt_address or data.get("network") != cfg.usdt_network:
        raise PaypalError("số USDT hoặc địa chỉ ví không khớp cấu hình")
    return str(data["amount"]), data.get("paid") is True


class PaypalMixin:
    async def usdt_due(self, order):
        """(số USDT khách phải gửi, tiền đã tới ví chưa)."""
        if not self.cfg.usdt_shared:
            return self.usdt_text(order), False
        amount, arrived = await usdt_intent(self.cfg, self.web, order.id, order.left, order.rate)
        self.store.set_usdt(order.id, order.left, amount)
        return amount, arrived

    def usdt_text(self, order):
        """Số USDT đã báo cho khách."""
        return self.store.usdt_of(order.id, order.left) or str(usdt_amount(order.left, order.rate or self.cfg.usdt_rate, order.id))

    def paypal_ok(self, order):
        """Đơn này có trả bằng PayPal được không. Lúc chạy thử thì chỉ đơn của admin."""
        cfg = self.cfg
        who = cfg.paypal == "live" or (cfg.paypal == "admin" and order.user_id in cfg.admins)
        return who and cfg.paypal_min <= order.left <= MOST

    async def send_paypal(self, update, order, lang):
        """Màn hình có số USD và nút mở trang PayPal."""
        try:
            url, usd, real = await checkout(self.cfg, self.web, order.id, order.left, f"https://t.me/{self.app.bot.username}")
            if not real and order.user_id not in self.cfg.admins:
                raise PaypalError("đang ở chế độ thử")
        except PaypalError as exc:
            log.error("không mở được trang PayPal cho đơn %s: %s", order.id, exc)
            text, buttons = self.offer(order, lang, without="paypal")
            return await self.show(update, t(lang, "paypal_down") + "\n\n" + text, buttons)
        now = self.store.order(order.id)
        if now.state not in UNPAID or now.claimed or now.left != order.left:  # đơn vừa đổi trong lúc chờ
            return await self.pay(update, now, lang)
        text = t(lang, "pay_head", id=order.id, name=self.name(order, lang), left=self.cash(order, order.left, lang))
        if order.paid:
            text += t(lang, "paid_part", paid=self.cash(order, order.paid, lang), price=self.cash(order, order.amount, lang))
        text += t(lang, "paypal", usd=escape(usd)) + ("" if real else "\n\n🧪 PayPal đang ở chế độ thử, không có tiền thật.")
        back = InlineKeyboardButton(t(lang, "other_way_btn"), callback_data=f"o:{order.id}")
        await self.show(
            update, text, [[InlineKeyboardButton(t(lang, "paypal_open", usd=usd), url=url)], [*self.contact(lang, order.id), back]]
        )
