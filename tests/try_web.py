"""Bot với Telegram giả và đơn mẫu, để thử web admin trên máy này. Không dùng token thật, không gửi gì ra ngoài.

    WEB_SECRET=... WEB_LISTEN=127.0.0.1:8121 WEB_URL=http://localhost:3170 python tests/try_web.py thu-muc

Link đăng nhập nằm trong thu-muc/link.txt, tự đổi khi đã dùng.
"""

import asyncio
import os
import random
import sys
import time
from pathlib import Path

from test_flow import ADMIN, World, one_of_each

from mrbot.web import Web

DAY = 86400
NAMES = {11: "Minh Trần", 12: "Lan Phạm", 13: "Hoàng Nguyễn", 14: "Emma", 15: "Quỳnh Lê", 16: "Tuấn Vũ"}
LINKS = [
    ("https://www.tiktok.com/@shop.mau/video/7234567890123456789", 1_000_000, "1-3 ngày", 15),
    ("https://www.facebook.com/groups/thumau2026", 5_000_000, "2-14 ngày", 30),
    ("https://www.youtube.com/watch?v=dQw4w9WgXcQ", 2_500_000, "5 ngày", 7),
    ("https://www.instagram.com/p/CxYzAbCdEfG/", 1_500_000, "3 ngày", 0),
]


async def main(folder):
    folder.mkdir(parents=True, exist_ok=True)
    env = {k: os.environ[k.upper()] for k in ("web_secret", "web_listen", "web_url")}
    async with World(folder, stars_rate=338, usdt_address="Txyz", usdt_rate=26000, **env) as w:
        w.user = lambda uid: {"id": uid, "is_bot": False, "first_name": NAMES.get(uid, "Nash"), "username": f"mau_{uid}"}
        store = w.store
        if not store.order(1001):
            pick = random.Random(7)
            for uid in (ADMIN, *NAMES):
                await w.say(uid, "/start")
                await w.tap(uid, "l:en" if uid == 14 else "l:vi")
            store.set_prices({("facebook", "group"): (5_000_000, "2-14 ngày", 30), ("tiktok", "vid"): (1_000_000, "1-3 ngày", 15)})
            for ago in range(13, 0, -1):  # hai tuần trước
                for _ in range(pick.randint(0, 3)):
                    link, amount, eta, days = pick.choice(LINKS)
                    uid = pick.choice(list(NAMES))
                    await w.say(uid, f"{link}?n={ago}{w.i}")
                    oid = store.of_user(uid, 1)[0].id
                    store.quote(oid, 0, amount, eta, days, ADMIN)
                    store.money_in(f"hub:{oid}", oid, amount, f"MR{oid}")
                    store.approve(oid, ADMIN)
                    store.finish(oid, ADMIN)
                    with store.tx() as db:
                        db.execute("UPDATE orders SET created=created-?, updated=updated-? WHERE id=?", (ago * DAY, ago * DAY, oid))
                        for table in ("events", "payments", "log"):
                            db.execute(f"UPDATE {table} SET at=at-? WHERE order_id=?", (ago * DAY, oid))
            await one_of_each(w)
            for uid, (link, *_), text in zip(
                (12, 13, 14), LINKS, ("Shop ơi link này giá bao nhiêu?", "Làm nhanh trong 2 ngày được không?", ""), strict=False
            ):
                await w.say(uid, link)
                if text:
                    await w.say(uid, text)
            await w.deal(15, LINKS[1][0])
            oid = store.of_user(15, 1)[0].id
            await w.pay_stars(15, f"mr:{oid}:5000000", 14800)
            store.refuse(oid, ADMIN)
            store.money_in("hub:la", None, 700_000, "NGUYEN VAN A chuyen tien")
        w.bot.webapi = Web(w.bot, asyncio.get_running_loop())
        link, code = folder / "link.txt", ""
        print("Bot thử đang chạy", flush=True)
        while True:
            if not store.login_waiting(code):
                code = store.login_new(ADMIN, 300)
                link.write_text(f"{w.cfg.web_url}/{code}/\n", encoding="utf-8")
            await w.bot.flush()
            await asyncio.sleep(1)


if __name__ == "__main__":
    print(time.strftime("%H:%M:%S"), flush=True)
    asyncio.run(main(Path(sys.argv[1])))
