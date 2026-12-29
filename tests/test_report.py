"""Thống kê theo kỳ, và mỗi đơn chỉ một thẻ trong khung chat của admin."""

import time

from test_flow import ADMIN, GROUP, KH, KH2, buttons_in, run

from mrbot.commands import period

DAY = 86400
FRIDAY = 1798160400  # 25/12/2026 08:00 giờ Việt Nam


def day(at):
    return time.strftime("%d/%m %H:%M", time.gmtime(at + 7 * 3600))


def test_periods_follow_vietnam_time():
    assert [day(period(k, FRIDAY)[1]) for k in ("today", "week", "month")] == ["25/12 00:00", "19/12 00:00", "01/12 00:00"]
    late = FRIDAY - 8 * 3600 + 30 * 60  # 00:30 ngày 25 ở Việt Nam, giờ quốc tế vẫn là ngày 24
    assert day(period("today", late)[1]) == "25/12 00:00"
    assert period("month", FRIDAY)[0] == "Tháng 12/2026"


def shift(w, oid, days):
    with w.store.tx() as db:
        db.execute("UPDATE orders SET created=created-? WHERE id=?", (days * DAY, oid))
        for table in ("events", "payments", "returns"):
            db.execute(f"UPDATE {table} SET at=at-? WHERE order_id=?", (days * DAY, oid))


def test_report_counts_each_thing_on_its_day(tmp_path):
    async def story(w):
        s = w.store
        for i in range(5):
            await w.deal(KH, f"{GROUP}{i}")
        await w.say(KH, "https://www.tiktok.com/@a/video/7234567890123456789")
        for oid in (1001, 1002, 1003, 1004):
            s.money_in(f"t{oid}", oid, 5_000_000)
            s.approve(oid, ADMIN)
        shift(w, 1001, 400)  # nhận và chốt năm ngoái, hôm nay mới xong
        s.finish(1001, ADMIN)
        s.finish(1002, ADMIN)
        s.reopen(1002, ADMIN)
        s.finish(1002, ADMIN)  # làm lại rồi xong: vẫn là một đơn
        s.refuse(1003, ADMIN)
        s.refunded(1003, ADMIN)
        s.money_in("part", 1005, 1_000_000)
        s.cancel(1005, KH)  # chưa trả đủ đã dừng: không tính là chốt hay không làm được
        got = s.report(period("month")[1])
        want = {"links": 5, "closed": 3, "done": 2, "failed": 1, "doing": 1, "money": 16_000_000, "back": 5_000_000}
        assert {k: got[k] for k in want} == want and got["top"] == [("facebook", 4), ("tiktok", 1)]
        assert s.report()["closed"] == 4 and s.report()["money"] == 21_000_000
        out = await w.say(ADMIN, "📊 Thống kê")
        assert "Link nhận: <b>5</b>" in out and "Còn lại: <b>11.000.000đ" in out and "Facebook 4 · TikTok 1" in out
        assert [b for b in buttons_in(w, ADMIN) if "stats" in b] == [f"A:stats:{k}" for k in ("today", "week", "month", "all")]
        assert "Từ trước tới nay" in await w.tap(ADMIN, "A:stats:all") and "Link nhận: <b>6</b>" in w.seen(ADMIN)
        assert "Tháng" in await w.tap(ADMIN, "A:stats:zzz")
        s.forget(KH)  # xoá link và chữ của khách không làm sai số liệu
        assert s.report()["done"] == 2 and s.report()["closed"] == 4 and s.report()["back"] == 5_000_000

    run(tmp_path, story)


def deleted(w):
    return [int(d["message_id"]) for n, d in w.tg.calls if n == "deleteMessage" and int(d["chat_id"]) == ADMIN]


def test_only_one_card_per_order(tmp_path):
    async def story(w):
        await w.say(KH, GROUP)
        first = w.store.card_set(ADMIN, 1001, 999)  # số tin của thẻ đầu tiên
        assert first
        w.store.card_set(ADMIN, 1001, first)
        await w.deal(KH, GROUP)
        w.store.money_in("t", 1001, 5_000_000)
        w.tg.calls.clear()
        await w.bot.flush()
        assert deleted(w) == [first] and "đã trả đủ" in w.seen(ADMIN)
        await w.say(KH2, GROUP + "2")
        assert not deleted(w)  # đơn khác thì không đụng tới
        await w.tap(KH, "o:1001")
        assert not deleted(w)

    run(tmp_path, story)


def test_reply_to_the_card(tmp_path):
    async def story(w):
        await w.say(KH, GROUP)
        card = w.store.card_set(ADMIN, 1001, 555)
        w.store.card_set(ADMIN, 1001, card)
        chat = {"id": ADMIN, "type": "private"}
        old = {"message_id": card, "date": 1, "chat": chat, "text": "x"}
        body = {"message_id": 9000, "date": 1, "chat": chat, "from": w.user(ADMIN), "text": "3 triệu nhé", "reply_to_message": old}
        assert "Đã gửi khách, đơn #1001" in await w.feed(ADMIN, {"message": body}) and "3 triệu nhé" in w.seen(KH)

    run(tmp_path, story)


def test_old_keyboard_still_works(tmp_path):
    async def story(w):
        for old, new in (
            ("💬 Chờ báo giá", "Chờ chốt"),
            ("💬 Đang trao đổi", "Chờ chốt"),
            ("🛠 Đơn cần làm", "Không có đơn"),
            ("💰 Bảng giá", "Link nhận"),
        ):
            assert new in await w.say(ADMIN, old) and "📊 Thống kê" in w.seen(ADMIN), old

    run(tmp_path, story)
