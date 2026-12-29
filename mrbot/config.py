"""Cấu hình đọc từ .env. Thiếu PAYMENT_HUB_SECRET thì admin xác nhận tiền bằng tay."""

import os
from dataclasses import dataclass, replace

BANK_BINS = {
    "vcb": "970436",
    "mb": "970422",
    "acb": "970416",
    "tcb": "970407",
    "bidv": "970418",
    "icb": "970415",
    "vpb": "970432",
    "tpb": "970423",
}


def _get(name, default=""):
    return (os.getenv(name) or default).strip()


@dataclass(frozen=True)
class Settings:
    token: str = ""
    admins: tuple = ()
    db: str = "data/bot.db"
    bank_code: str = "vcb"
    bank_name: str = "Vietcombank"
    account_no: str = ""
    account_name: str = ""
    hub_secret: str = ""
    http_port: int = 8120
    allow_sandbox: bool = False
    usdt_address: str = ""
    usdt_network: str = "TRC20"
    usdt_rate: int = 0
    support: str = ""
    website: str = ""
    stars_rate: int = 0  # số đồng cho 1 sao Telegram; 0 là không nhận sao
    web_secret: str = ""  # khoá chung với web admin; trống là không nối
    web_listen: str = "127.0.0.1:8121"  # nơi web admin gọi vào, chỉ trong máy
    web_url: str = ""  # địa chỉ website, để làm link đăng nhập
    hub_url: str = ""  # nơi xin trang PayPal
    paypal: str = "off"  # off, admin (chỉ admin thấy, để thử) hoặc live
    paypal_min: int = 126_000  # đơn nhỏ hơn thì phí PayPal quá lớn
    test: bool = False  # chỉ admin dùng được, giá mẫu, không có tiền thật

    @property
    def bank(self):
        return bool(self.account_no)

    @property
    def usdt(self):
        return bool(self.usdt_address and self.usdt_rate)

    @property
    def usdt_shared(self):  # ví dùng chung: xin số tiền riêng cho từng đơn
        return bool(self.usdt and self.hub_url and self.hub_secret)

    @property
    def auto(self):  # tiền chuyển khoản tự báo về
        return bool(self.hub_secret)

    @classmethod
    def from_env(cls):
        try:
            admins = tuple(int(x) for x in _get("ADMIN_IDS").replace(",", " ").split())
            port, rate, stars = int(_get("HTTP_PORT", "8120")), int(_get("USDT_RATE", "0")), int(_get("STARS_RATE", "338"))
            paypal_min = int(_get("PAYPAL_MIN_VND", "126000"))
        except ValueError:
            raise ValueError("ADMIN_IDS, HTTP_PORT, USDT_RATE, STARS_RATE và PAYPAL_MIN_VND phải là số.") from None
        s = cls(
            _get("BOT_TOKEN"),
            admins,
            _get("DB_PATH", "data/bot.db"),
            _get("PAYMENT_BANK_CODE", "vcb").lower(),
            _get("PAYMENT_BANK_NAME", "Vietcombank"),
            _get("PAYMENT_ACCOUNT_NO"),
            _get("PAYMENT_ACCOUNT_NAME"),
            _get("PAYMENT_HUB_SECRET"),
            port,
            _get("PAYMENT_ALLOW_SANDBOX").lower() == "true",
            _get("USDT_ADDRESS"),
            _get("USDT_NETWORK", "TRC20"),
            rate,
            _get("SUPPORT"),
            _get("WEBSITE"),
            stars,
            _get("WEB_SECRET"),
            _get("WEB_LISTEN", "127.0.0.1:8121"),
            _get("WEB_URL").rstrip("/"),
            _get("PAYMENT_HUB_URL").rstrip("/"),
            _get("PAYPAL_PAYMENTS", "off").lower(),
            paypal_min,
        )
        if _get("TEST_MODE").lower() == "true":  # dữ liệu riêng, không dùng tài khoản thật
            s = replace(s, test=True, db="data/test.db", account_no="TEST", account_name="KHÔNG CHUYỂN TIỀN", hub_secret="", paypal="off")
        s.validate()
        return s

    def validate(self):
        if not self.token:
            raise ValueError("Thiếu BOT_TOKEN trong .env.")
        if not self.admins or any(a <= 0 for a in self.admins):
            raise ValueError("Thiếu ADMIN_IDS (số ID Telegram của admin) trong .env.")
        if not self.bank and not self.usdt and not self.stars_rate:
            raise ValueError("Cần ít nhất một cách trả tiền: PAYMENT_ACCOUNT_NO, USDT_ADDRESS cùng USDT_RATE, hoặc STARS_RATE.")
        if self.bank and self.bank_code not in BANK_BINS:
            raise ValueError("PAYMENT_BANK_CODE không có trong danh sách: " + ", ".join(BANK_BINS))
        if self.hub_secret and len(self.hub_secret) < 32:
            raise ValueError("PAYMENT_HUB_SECRET phải dài từ 32 ký tự.")
        if self.paypal not in ("off", "admin", "live"):
            raise ValueError("PAYPAL_PAYMENTS phải là off, admin hoặc live.")
        if self.paypal != "off" and (not self.hub_secret or not self.hub_url.startswith(("https://", "http://127.0.0.1:"))):
            raise ValueError("PayPal cần PAYMENT_HUB_SECRET, và PAYMENT_HUB_URL là https:// hoặc http://127.0.0.1:cổng.")
        if self.web_secret:
            host, _, port = self.web_listen.rpartition(":")
            here = self.web_listen[5:] if self.web_listen.startswith("unix:") else host in ("127.0.0.1", "localhost") and port.isdigit()
            if len(self.web_secret) < 32 or not here or not self.web_url.startswith(("https://", "http://localhost")):
                raise ValueError(
                    "Nối web admin cần WEB_SECRET từ 32 ký tự, WEB_URL https://, và WEB_LISTEN là 127.0.0.1:cổng hoặc unix:đường dẫn."
                )
        if not 1 <= self.http_port <= 65535 or self.usdt_rate < 0 or self.stars_rate < 0:
            raise ValueError("HTTP_PORT, USDT_RATE hoặc STARS_RATE sai.")
