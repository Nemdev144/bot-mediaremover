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
    test: bool = False  # chỉ admin dùng được, giá mẫu, không có tiền thật

    @property
    def bank(self):
        return bool(self.account_no)

    @property
    def usdt(self):
        return bool(self.usdt_address and self.usdt_rate)

    @property
    def auto(self):  # tiền chuyển khoản tự báo về
        return bool(self.hub_secret)

    @classmethod
    def from_env(cls):
        try:
            admins = tuple(int(x) for x in _get("ADMIN_IDS").replace(",", " ").split())
            port, rate = int(_get("HTTP_PORT", "8120")), int(_get("USDT_RATE", "0"))
        except ValueError:
            raise ValueError("ADMIN_IDS, HTTP_PORT và USDT_RATE phải là số.") from None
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
        )
        if _get("TEST_MODE").lower() == "true":  # dữ liệu riêng, không dùng tài khoản thật
            s = replace(s, test=True, db="data/test.db", account_no="TEST", account_name="KHÔNG CHUYỂN TIỀN", hub_secret="")
        s.validate()
        return s

    def validate(self):
        if not self.token:
            raise ValueError("Thiếu BOT_TOKEN trong .env.")
        if not self.admins or any(a <= 0 for a in self.admins):
            raise ValueError("Thiếu ADMIN_IDS (số ID Telegram của admin) trong .env.")
        if not self.bank and not self.usdt:
            raise ValueError("Cần ít nhất một cách trả tiền: PAYMENT_ACCOUNT_NO, hoặc USDT_ADDRESS cùng USDT_RATE.")
        if self.bank and self.bank_code not in BANK_BINS:
            raise ValueError("PAYMENT_BANK_CODE không có trong danh sách: " + ", ".join(BANK_BINS))
        if self.hub_secret and len(self.hub_secret) < 32:
            raise ValueError("PAYMENT_HUB_SECRET phải dài từ 32 ký tự.")
        if not 1 <= self.http_port <= 65535 or self.usdt_rate < 0:
            raise ValueError("HTTP_PORT hoặc USDT_RATE sai.")
