import logging
import sys

from dotenv import load_dotenv
from telegram import Update
from telegram.error import InvalidToken

from .bot import Bot
from .catalog import PLATFORMS
from .config import Settings
from .store import Store

# Giá gợi ý mẫu, chỉ dùng khi TEST_MODE=true.
TEST_PRICES = {(p, k): (1_000_000, "1-7 ngày", 7) for p, (_, types) in PLATFORMS.items() for k, *_ in types} | {
    ("facebook", "page"): (3_000_000, "2-14 ngày", 30),
    ("facebook", "group"): (5_000_000, "2-14 ngày", 30),
    ("facebook", "post"): (500_000, "1-48 giờ", 7),
    ("tiktok", "ch"): (5_000_000, "2-14 ngày", 30),
}


def main():
    load_dotenv(".env")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # địa chỉ gọi Telegram có chứa token
    try:
        cfg = Settings.from_env()
    except ValueError as exc:
        sys.exit(f"Chưa chạy được: {exc}")
    store = Store(cfg.db, cfg.admins, first=1001 if cfg.test else 2001)  # nút của đơn thử không trùng số đơn thật
    if cfg.test and not store.prices():
        store.set_prices(TEST_PRICES)
    if cfg.test:  # dữ liệu thử của bản cũ chưa có bảo hành: thêm vào các giá mẫu chưa ai sửa
        now = store.prices()
        store.set_prices({k: v for k, v in TEST_PRICES.items() if now.get(k) == (*v[:2], 0)})
    try:
        Bot(cfg, store).build().run_polling(allowed_updates=[Update.MESSAGE, Update.CALLBACK_QUERY, Update.PRE_CHECKOUT_QUERY])
    except InvalidToken:
        sys.exit("Chưa chạy được: Telegram không nhận BOT_TOKEN, kiểm tra lại token.")


main()
