"""Mã chuyển khoản, mã QR và cổng nhận báo tiền vào."""

from __future__ import annotations

import hashlib
import hmac
import io
import json
import logging
import re
import threading
import time
from decimal import ROUND_UP, Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import qrcode

from .config import BANK_BINS

log = logging.getLogger(__name__)
PREFIX = "MRPAY"
PATH = "/api/internal/payments/hub"
MAX_BODY, MAX_SKEW = 64 * 1024, 300


def _luhn(digits):
    total = 0
    for i, c in enumerate(reversed(digits)):
        v = int(c) * (1 if i % 2 else 2)
        total += v - 9 if v > 9 else v
    return str(-total % 10)


def pay_code(oid):
    """Nội dung chuyển khoản: MRPAY + 7 số của đơn + 1 số kiểm tra, để gõ nhầm không vào đơn người khác."""
    body = f"{int(oid):07d}"
    return PREFIX + body + _luhn(body)


def order_from_code(code):
    m = re.match(rf"(?:{PREFIX})?([0-9]{{7}})([0-9])", str(code or "").strip(), re.I)  # ngân hàng có thể dính thêm chữ phía sau
    return int(m[1]) if m and _luhn(m[1]) == m[2] else None


def usdt_amount(amount, rate, oid):
    """Số USDT, cộng vài phần nghìn theo số đơn để admin phân biệt được từng khoản."""
    return (Decimal(amount) / Decimal(rate)).quantize(Decimal("0.01"), ROUND_UP) + Decimal(oid % 10) / 1000


def _field(tag, value):
    return f"{tag}{len(str(value)):02d}{value}"


def _crc16(text):
    crc = 0xFFFF
    for byte in text.encode():
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021 if crc & 0x8000 else crc << 1) & 0xFFFF
    return f"{crc:04X}"


def qr_text(cfg, content, amount):
    """Chuỗi VietQR chuẩn NAPAS."""
    to = _field("00", BANK_BINS[cfg.bank_code]) + _field("01", cfg.account_no)
    text = (
        _field("00", "01")
        + _field("01", "12")
        + _field("38", _field("00", "A000000727") + _field("01", to) + _field("02", "QRIBFTTA"))
        + _field("53", "704")
        + _field("54", int(amount))
        + _field("58", "VN")
        + _field("62", _field("08", content))
        + "6304"
    )
    return text + _crc16(text)


def qr_png(cfg, content, amount):
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=10, border=4)
    qr.add_data("BOT DANG THU - KHONG CHUYEN TIEN" if cfg.test else qr_text(cfg, content, amount))
    out = io.BytesIO()
    qr.make_image(fill_color="black", back_color="white").save(out, format="PNG")
    return out.getvalue()


def signed_ok(secret, stamp, signature, body, now=None):
    try:
        if abs((now or time.time()) - int(stamp)) > MAX_SKEW:
            return False
    except (TypeError, ValueError):
        return False
    want = hmac.new(secret.encode(), f"{stamp}.".encode() + body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(want.encode(), str(signature or "").strip().lower().encode())


def handle(cfg, store, body):
    """(mã HTTP, nội dung). 4xx: hub dừng và báo admin; 5xx: hub gửi lại."""
    try:
        data = json.loads(body)
        tx, amount = str(data["transaction_id"]).strip(), data["amount"]
        if not tx or type(amount) is not int or amount <= 0:
            raise ValueError
    except (ValueError, KeyError, TypeError):
        return 422, "bad payload"
    if data.get("sandbox") and not cfg.allow_sandbox:
        return 200, "sandbox ignored"
    if str(data.get("currency") or "VND").upper() != "VND":
        return 422, "currency"
    content = str(data.get("content") or "")
    if tx.startswith("paypal:"):
        content += " · " + str(data.get("amount_paid") or "PayPal")  # số khách thật sự trả, để lúc hoàn tiền còn đối chiếu
    return 200, store.money_in("hub:" + tx, order_from_code(data.get("code")), amount, content)


class Receiver:
    """Cổng HTTP nội bộ (127.0.0.1) nhận báo tiền vào."""

    def __init__(self, cfg, store, wake, health=lambda: (True, {"result": "up"})):
        class Handler(BaseHTTPRequestHandler):
            timeout = 10

            def log_message(self, *args):
                pass

            def reply(self, code, text, **more):
                body = json.dumps({"ok": code < 300, "result": text, **more}).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.path != "/health":
                    return self.reply(404, "not found")
                good, about = health()
                self.reply(200 if good else 503, about.pop("result"), **about)

            def do_POST(self):
                size = self.headers.get("Content-Length", "")
                if self.path != PATH:
                    return self.reply(404, "not found")
                if not size.isascii() or not size.isdigit() or int(size) > MAX_BODY:
                    self.close_connection = True
                    return self.reply(413, "size")
                body = self.rfile.read(int(size))
                if not cfg.hub_secret or not signed_ok(
                    cfg.hub_secret, self.headers.get("X-Hub-Timestamp"), self.headers.get("X-Hub-Signature"), body
                ):
                    return self.reply(401, "signature")
                try:
                    code, text = handle(cfg, store, body)
                except Exception:
                    log.exception("không ghi được tiền vào")
                    return self.reply(500, "retry")
                log.info("báo tiền: %s %s", code, text)
                self.reply(code, text)
                wake()

        self.server = ThreadingHTTPServer(("127.0.0.1", cfg.http_port), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()
