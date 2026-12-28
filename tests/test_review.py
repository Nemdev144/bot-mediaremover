"""Các lỗi tìm ra trong đợt soát 25/12/2026, mỗi lỗi một bài."""

import asyncio
import os
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest
from telegram.error import BadRequest
from test_flow import ADMIN, GROUP, KH, KH2, run

from mrbot.deal import parse_quote
from mrbot.links import recognise
from mrbot.store import Store
from mrbot.texts import eta

PAY = "mr:1001:5000000"


def star(charge, uid=KH, payload=PAY, stars=14800, back=False):
    who = {"type": "user", "transaction_type": "invoice_payment", "user": {"id": uid, "is_bot": False, "first_name": "x"}}
    side = "receiver" if back else "source"
    return {"id": charge, "amount": stars, "date": 1, side: who | ({} if back else {"invoice_payload": payload})}


# ----- hoàn tiền


def test_refund_goes_straight_to_the_admin(tmp_path):
    async def story(w):
        await w.deal(KH, GROUP)
        w.store.money_in("t", 1001, 5_000_000)
        out = await w.tap(ADMIN, "A:no:1001")
        assert "nhắn thẳng bạn" in out and "t.me/hotro?text=" in w.seen(KH) and "số tài khoản" not in w.seen(KH)
        for text in ("VCB 0123456789 NGUYEN VAN A", "cảm ơn bạn nhé"):
            await w.say(KH, text)
            assert text in w.seen(ADMIN)  # khách vẫn nhắn trong bot thì admin vẫn nhận được, không câu nào đè câu nào
        assert w.store.order(1001).refund_to == ""
        await w.tap(ADMIN, "A:back:1001")
        assert "Đã hoàn 5.000.000đ" in w.seen(KH) and w.store.stats()["refunded"] == 5_000_000

    run(tmp_path, story, support="@hotro")


def test_money_after_the_refund_can_be_returned(tmp_path):
    async def story(w):
        await w.deal(KH, GROUP)
        w.store.money_in("a", 1001, 5_000_000)
        w.store.refuse(1001, ADMIN)
        w.store.refunded(1001, ADMIN)
        w.store.money_in("b", 1001, 700_000)
        out = await w.tap(ADMIN, "A:v:1001")
        assert "Cần trả lại khách 700.000đ" in out and "A:ask:over:1001:700000" in out
        assert w.store.stats()["refunded"] == 5_000_000
        await w.tap(ADMIN, "A:over:1001:700000")
        assert "Đã hoàn 700.000đ" in w.seen(KH) and "ALERT" in await w.tap(ADMIN, "A:over:1001:700000")
        assert w.store.stats()["refunded"] == 5_700_000 and "Cần trả lại" not in await w.tap(ADMIN, "A:v:1001")

    run(tmp_path, story)


def test_overpaid_then_failed_refunds_only_what_is_left(tmp_path):
    async def story(w):
        await w.deal(KH, GROUP)
        w.store.money_in("a", 1001, 6_000_000)
        assert w.store.order(1001).over == 1_000_000
        assert w.store.over_returned(1001, 1_000_000, ADMIN) and not w.store.over_returned(1001, 1_000_000, ADMIN)
        assert "Cần hoàn: <b>5.000.000đ" in await w.tap(ADMIN, "A:no:1001")
        w.store.refunded(1001, ADMIN)
        assert w.store.stats()["refunded"] == 6_000_000 and w.store.order(1001).over == 0

    run(tmp_path, story)


def test_stars_that_telegram_refuses_to_return(tmp_path):
    async def story(w):
        await w.deal(KH, GROUP)
        await w.pay_stars(KH, PAY, 14800)
        await w.tap(ADMIN, "A:no:1001")
        w.tg.no_refund = "BALANCE_TOO_LOW"
        assert "A:ask:backx:1001" in await w.tap(ADMIN, "A:back:1001")
        assert "5.000.000đ" in await w.tap(ADMIN, "A:ask:backx:1001")
        await w.tap(ADMIN, "A:backx:1001")
        assert w.store.order(1001).state == "refunded" and not w.store.stars_of(1001)

    run(tmp_path, story, stars_rate=338)


def test_unneeded_stars_stuck_tells_the_admin_once(tmp_path):
    async def story(w):
        await w.deal(KH, GROUP)
        w.store.money_in("bank", 1001, 5_000_000)
        w.tg.no_refund = "BALANCE_TOO_LOW"
        await w.stars_taken(KH, PAY, 14800)
        assert "Chưa trả lại được 14.800 sao" in w.seen(ADMIN)
        await w.bot.return_unneeded_stars()
        assert not w.store.notices()

    run(tmp_path, story, stars_rate=338)


# ----- tiền vào


def test_part_payment_is_seen_by_the_admin(tmp_path):
    async def story(w):
        await w.deal(KH, GROUP)
        w.store.money_in("a", 1001, 2_000_000)
        await w.bot.flush()
        assert "Mới nhận 2.000.000đ, còn thiếu 3.000.000đ" in w.seen(ADMIN)
        assert "A:v:1001" in await w.say(ADMIN, "/viec") and w.store.stats()["todo"] == 1

    run(tmp_path, story)


def test_bank_notice_after_confirming_by_hand(tmp_path):
    async def story(w):
        await w.deal(KH, GROUP)
        await w.tap(ADMIN, "A:got:1001:5000000")
        assert w.store.money_in("hub:x", 1001, 5_000_000) == "matched"
        assert w.store.money_in("hub:x", 1001, 5_000_000) == "duplicate"
        w.tg.calls.clear()
        await w.bot.flush()
        assert "không cộng thêm" in w.seen(ADMIN) and "5.000.000đ" in w.seen(ADMIN)
        assert w.store.order(1001).paid == 5_000_000 and w.store.stats()["total"] == 5_000_000
        assert w.store.money_in("hub:y", 1001, 5_000_000) == "extra"  # khoản thứ hai là tiền thật

    run(tmp_path, story)


def test_unknown_money_is_moved_not_added(tmp_path):
    async def story(w):
        await w.deal(KH, GROUP)
        assert w.store.money_in("hub:z", None, 5_000_000, "chuyen tien") == "unknown"
        w.tg.calls.clear()
        await w.bot.flush()
        give = next(x for x in w.seen(ADMIN).split('"') if x.startswith("A:give:"))
        await w.tap(ADMIN, give)
        assert "Chưa gắn được" in await w.say(ADMIN, "999")
        await w.tap(ADMIN, give)
        assert "Đã cộng tiền vào đơn" in await w.say(ADMIN, "#1001")
        assert w.store.order(1001).state == "doing" and w.store.stats()["total"] == 5_000_000
        await w.tap(ADMIN, give)
        assert "Chưa gắn được" in await w.say(ADMIN, "1001") and w.store.order(1001).paid == 5_000_000
        await w.tap(KH2, give)
        await w.say(KH2, "1001")
        assert w.store.order(1001).paid == 5_000_000

    run(tmp_path, story)


def test_right_code_but_no_price_names_the_order(tmp_path):
    async def story(w):
        await w.say(KH, GROUP)
        w.store.money_in("hub:q", 1001, 300_000, "MRPAY")
        await w.bot.flush()
        assert "có mã của đơn #1001" in w.seen(ADMIN)

    run(tmp_path, story)


def test_stars_we_missed_are_written_later(tmp_path):
    async def story(w):
        await w.deal(KH, GROUP)
        real, w.store.star_paid = w.store.star_paid, lambda *a: (_ for _ in ()).throw(sqlite3.OperationalError("disk full"))
        wait, asyncio.sleep = asyncio.sleep, lambda s: wait(0)
        try:
            out = await w.stars_taken(KH, PAY, 14800, "c9")
        finally:
            asyncio.sleep, w.store.star_paid = wait, real
        assert "không cần trả lại" in out and w.bot.errors == 1 and w.store.order(1001).paid == 0
        other = [star(f"old{i}", payload="khac") for i in range(120)]
        w.tg.stars = [*other, star("gone"), star("gone", back=True), star("c9")]
        for _ in range(2):
            await w.bot.missed_stars()
        order = w.store.order(1001)
        assert order.state == "doing" and order.paid == 5_000_000
        await w.bot.flush()
        assert "Khách đã trả đủ" in w.seen(ADMIN)

    run(tmp_path, story, stars_rate=338)


def test_missed_stars_for_a_changed_order_are_left_to_the_admin(tmp_path):
    async def story(w):
        await w.deal(KH, GROUP)
        w.store.money_in("bank", 1001, 5_000_000)
        w.tg.stars = [star("c1"), star("c2", payload="mr:7777:5000000"), star("c3", uid=KH2)]
        await w.bot.missed_stars()
        await w.bot.missed_stars()
        assert [n["kind"] for n in w.store.notices()].count("admin_note") == 3
        assert w.store.order(1001).paid == 5_000_000 and not w.store.stars_to_return()

    run(tmp_path, story, stars_rate=338)


# ----- báo giá


@pytest.mark.parametrize(
    "text,want",
    [
        ("7tr, BH60", (7_000_000, "2 ngày", 60)),
        ("7tr 3-10 ngày", (7_000_000, "3-10 ngày", 30)),
        ("7tr,3 ngày, bh 7", (7_000_000, "3 ngày", 7)),
        ("7 triệu 3 ngày", (7_000_000, "3 ngày", 30)),
        ("7tr5, 3 ngày", (7_500_000, "3 ngày", 30)),
        ("1,5tr", (1_500_000, "2 ngày", 30)),
    ],
)
def test_quotes_as_typed_on_a_phone(text, want):
    assert parse_quote(text, (1, "2 ngày", 30)) == want


@pytest.mark.parametrize("text", ["7tr 30", "1tr 250", "7tr, 30"])
def test_unclear_quotes_are_refused(text):
    with pytest.raises(ValueError):
        parse_quote(text)


def test_very_low_price_is_asked_twice(tmp_path):
    async def story(w):
        await w.say(KH, GROUP)
        await w.tap(ADMIN, "A:price:1001:0")
        assert "thấp bất thường" in await w.say(ADMIN, "15.000") and w.store.order(1001).state == "quote"
        assert "thấp bất thường" in await w.say(ADMIN, "20.000")
        assert "Đã gửi khách giá chốt" in await w.say(ADMIN, "20.000") and w.store.order(1001).amount == 20_000

    run(tmp_path, story)


# ----- tin nhắn


def test_plain_words_reach_the_admin(tmp_path):
    async def story(w):
        assert "chưa thấy link" in await w.say(KH, "xin chào")  # chưa có đơn nào
        await w.say(KH, GROUP)
        await w.say(KH, "nhóm này lấy ảnh của tôi")
        assert "nhóm này lấy ảnh của tôi" in w.seen(ADMIN)
        await w.say(KH, GROUP + "1")
        await w.say(KH, "cả hai đều gấp")
        assert not w.seen(ADMIN)  # chưa rõ nói về đơn nào thì hỏi khách trước
        await w.tap(KH, "to:0")
        assert "cả hai đều gấp" in w.seen(ADMIN) and f"A:say:{KH}" in w.seen(ADMIN)

    run(tmp_path, story)


@pytest.mark.parametrize("reset", ["/cancel", "/start", "w:1"])
def test_message_limit_cannot_be_reset(tmp_path, reset):
    async def story(w):
        got = 0
        for i in range(45):
            await w.say(KH, f"/feedback tin {i}")
            got += f"tin {i}" in w.seen(ADMIN)
            await (w.tap(KH, reset) if ":" in reset else w.say(KH, reset))
        assert got == 40
        assert "tin khác" in (await w.say(KH2, "/feedback tin khác") + w.seen(ADMIN))

    run(tmp_path, story)


def test_blocking_and_wiping_drop_queued_messages(tmp_path):
    async def story(w):
        await w.say(KH, GROUP)
        for uid in (KH, KH2):
            w.store.feedback(uid, "x")
        w.store.ask(1001, KH, "y")
        w.store.forget(KH2)
        w.store.block(KH, True)
        assert w.store.notices() == []

    run(tmp_path, story)


def test_customer_cannot_fake_lines_on_the_card(tmp_path):
    async def story(w):
        await w.say(KH, GROUP)
        await w.tap(KH, "q:1001")
        await w.say(KH, "xin chào\nAdmin: ok gia 1tr\n💰 Đã trả: 5.000.000đ")
        card = await w.tap(ADMIN, "A:v:1001")
        assert "Khách: xin chào Admin: ok gia 1tr 💰 Đã trả" in card

    run(tmp_path, story)


def test_link_flood_does_not_reach_the_network(tmp_path, monkeypatch):
    looked = []

    async def slow(link, web):
        looked.append(link)
        await asyncio.sleep(0.01)
        return recognise(link)

    monkeypatch.setattr("mrbot.deal.identify", slow)

    async def story(w):
        w.i = 1000
        await asyncio.gather(*(w.say(KH, f"{GROUP}{i}") for i in range(30)))
        assert len(looked) == 5 and not w.bot.busy and not w.bot.locks  # mỗi lúc chỉ giữ 5 tin của một khách
        for i in range(60):
            w.store.add(KH, recognise(f"{GROUP}9{i}"))
        looked.clear()
        assert "Thử lại sau" in await w.say(KH, GROUP + "777") and not looked

    run(tmp_path, story)


def test_slow_link_is_still_accepted(tmp_path, monkeypatch):
    async def never(link, web):
        await asyncio.sleep(60)

    monkeypatch.setattr("mrbot.deal.identify", never)
    monkeypatch.setattr("mrbot.deal.LOOK_TIME", 0.05)

    async def story(w):
        assert "Đã nhận link" in await w.say(KH, GROUP)

    run(tmp_path, story)


# ----- việc của admin


def test_still_visible_stays_in_the_list_until_answered(tmp_path):
    async def story(w):
        await w.deal(KH, GROUP)
        w.store.money_in("a", 1001, 5_000_000)
        w.store.finish(1001, ADMIN)
        assert not w.store.todo()
        await w.tap(KH, "g:1001")
        assert [o.id for o in w.store.todo()] == [1001] and w.store.stats()["todo"] == 1
        w.store.reply(1001, ADMIN, "đang xem")
        assert not w.store.todo()

    run(tmp_path, story)


def test_deadline_for_the_admin(tmp_path):
    async def story(w):
        await w.deal(KH, GROUP, eta="2 ngày")
        w.store.money_in("a", 1001, 5_000_000)
        assert "· hạn " in await w.say(ADMIN, "/viec") and "Xong trước" in await w.tap(ADMIN, "A:v:1001")

        async def alert():
            w.bot.tidied = 0
            w.bot.tidy()
            w.tg.calls.clear()
            await w.bot.flush()
            return w.seen(ADMIN)

        assert "hẹn" not in await alert()
        with w.store.tx() as db:
            db.execute("UPDATE events SET at=at-1.5*86400")
        assert "Đơn sắp tới hẹn" in await alert() and "tới hẹn" not in await alert()
        with w.store.tx() as db:  # xong rồi làm lại sau 40 ngày: tính hạn mới
            db.execute("UPDATE events SET at=at-40*86400")
        w.store.finish(1001, ADMIN)
        w.store.reopen(1001, ADMIN)
        assert w.bot.deadline(w.store.order(1001)) > time.time() + 86400 and "hẹn" not in await alert()
        assert "lâu hơn dự kiến" not in await w.tap(KH, "o:1001")

    run(tmp_path, story)


def test_english_customer(tmp_path):
    async def story(w):
        await w.tap(KH, "l:en")
        assert "⭐ 14,800 Stars" in await w.deal(KH, GROUP)
        assert "Khách dùng tiếng Anh" in await w.tap(ADMIN, "A:v:1001")
        assert eta("en", "trong 3 ngày làm việc") == "within 3 working days"

    run(tmp_path, story, stars_rate=338)


# ----- độ bền


def test_expired_button_still_does_its_job(tmp_path, monkeypatch):
    async def late(self, *a, **k):
        raise BadRequest("Query is too old and response timeout expired or query id is invalid")

    async def story(w):
        await w.say(KH, GROUP)
        monkeypatch.setattr("telegram.CallbackQuery.answer", late)
        await w.say(ADMIN, "/admin_broadcast Chào")
        assert "Đang gửi cho 2 khách" in await w.tap(ADMIN, "A:cast:yes") and w.bot.errors == 0
        assert "đơn #1001" in await w.tap(KH, "o:1001")

    run(tmp_path, story)


def test_telegram_says_slow_down(tmp_path):
    async def story(w):
        for i in range(5):
            w.store.feedback(KH, f"tin {i}")
        w.tg.calls.clear()
        w.tg.slow_down = 300
        await w.bot.flush()
        await w.bot.flush()
        assert len(w.tg.calls) == 1 and 290 < w.bot.hold - time.time() < 310
        w.tg.slow_down, w.bot.hold = 0, 0
        await w.bot.flush()
        assert not w.store.notices() and "tin 4" in w.seen(ADMIN)

    run(tmp_path, story)


def test_notice_is_not_sent_twice(tmp_path):
    async def story(w):
        w.store.feedback(KH, "một lần thôi")
        real, w.store.notice_done = w.store.notice_done, lambda i: (_ for _ in ()).throw(sqlite3.OperationalError("locked"))
        w.tg.calls.clear()
        for _ in range(3):
            with pytest.raises(sqlite3.OperationalError):
                await w.bot.flush()
        w.store.notice_done = real
        await w.bot.flush()
        assert w.seen(ADMIN).count("một lần thôi") == 1 and not w.store.notices() and not w.bot.sent

    run(tmp_path, story)


def test_start_survives_a_rate_limit(tmp_path):
    async def story(w):
        w.tg.slow_down = 5
        await w.bot.start(w.app)
        assert w.bot.receiver and w.bot.sender
        w.tg.slow_down = 0
        w.bot.web = w.web
        await w.bot.stop(w.app)

    run(tmp_path, story, http_port=0)


def test_backup_keeps_only_whole_copies(tmp_path):
    Store(tmp_path / "data" / "bot.db").set_lang(KH, "vi")
    out = tmp_path / "backup"
    out.mkdir()
    (out / "bot-1.part").write_text("hỏng")
    script = Path(__file__).parents[1] / "deploy" / "backup.py"
    subprocess.run(
        [sys.executable, str(script), str(tmp_path / "data"), str(out)],
        check=True,
        capture_output=True,
        env={**os.environ, "PYTHONUTF8": "1"},
    )
    (copy,) = out.iterdir()
    assert copy.suffix == ".db" and Store(copy).user(KH)["lang"] == "vi"


def test_refunded_orders_of_the_previous_version(tmp_path):
    path = tmp_path / "old.db"
    Store(path)
    db = sqlite3.connect(path)
    db.execute("ALTER TABLE orders DROP COLUMN back")
    db.execute(
        "INSERT INTO orders(id,user_id,state,platform,may,link,sure,amount,paid,created,updated) VALUES(5,1,'refunded','facebook','[]','x',1,9,9,1,1)"
    )
    db.commit()
    db.close()
    for _ in range(2):
        order = Store(path).order(5)
        assert order.back == 9 and order.over == 0


# ----- màn hình theo mẫu 25/12/2026


@pytest.mark.parametrize("days,words", [(30, "còn bảo hành đến"), (99999, "bảo hành vĩnh viễn")])
def test_same_link_under_warranty(tmp_path, days, words):
    async def story(w):
        await w.deal(KH, GROUP, days=days)
        w.store.money_in("a", 1001, 5_000_000)
        w.store.finish(1001, ADMIN)
        out = await w.say(KH, GROUP)
        assert words in out and "g:1001" in out and w.store.order(1002) is None
        assert "Đã nhận link, đơn #1002" in await w.say(KH2, GROUP)  # khách khác thì là đơn riêng
        await w.tap(KH, "g:1001")
        assert "Khách báo" in w.seen(ADMIN) or "#1001" in w.seen(ADMIN)
        assert "Link này đã có đơn" in await w.say(KH, GROUP)  # đã báo rồi, không báo lần hai
        with w.store.tx() as db:
            db.execute("UPDATE orders SET until=1 WHERE id=1001")
        assert "đơn #1003" in await w.say(KH, GROUP)  # hết hạn thì là đơn mới

    run(tmp_path, story)


def test_no_warranty_means_a_new_order(tmp_path):
    async def story(w):
        await w.deal(KH, GROUP, days=0)
        w.store.money_in("a", 1001, 5_000_000)
        w.store.finish(1001, ADMIN)
        assert "đơn #1002" in await w.say(KH, GROUP)

    run(tmp_path, story)


def test_cancel_question_follows_the_price(tmp_path):
    async def story(w):
        await w.say(KH, GROUP)
        w.store.quote(1001, 0, 5_000_000, "", 0, ADMIN)
        assert "Giá đã chốt <b>5.000.000đ</b> sẽ mất" in await w.tap(KH, "d:1001")
        w.store.quote(1001, 1, 3_000_000, "", 0, ADMIN)
        assert "ALERT" in await w.tap(KH, "dy:1001:1") and w.store.order(1001).state == "wait"
        assert "3.000.000đ" in await w.tap(KH, "d:1001") and "Đã huỷ" in await w.tap(KH, "dy:1001:2")

    run(tmp_path, story)


@pytest.mark.parametrize("rate", [338, 0])
def test_offer_shows_the_price_in_stars(tmp_path, rate):
    async def story(w):
        await w.say(KH, GROUP)
        w.store.quote(1001, 0, 5_000_000, "2-14 ngày", 30, ADMIN)
        for out in (await w.tap(KH, "o:1001"), (await w.bot.flush(), w.seen(KH))[1]):
            assert ("⭐ 14.800 sao" in out) is bool(rate) and "Đơn #1001: giá chốt 5.000.000đ" in out

    run(tmp_path, story, stars_rate=rate)


def test_photo_gets_a_clear_answer(tmp_path):
    async def photo(w, album=None, name="photo"):
        size = {"file_id": "a", "file_unique_id": "b", "width": 9, "height": 9}
        msg = {"message_id": w.i + 1, "date": 1, "chat": {"id": KH, "type": "private"}, "from": w.user(KH)}
        msg |= {"photo": [size]} if name == "photo" else {name: {"file_id": "a", "file_unique_id": "b", "duration": 1}}
        return await w.feed(KH, {"message": msg | ({"media_group_id": album} if album else {})})

    async def story(w):
        out = await photo(w)
        assert "chưa nhận ảnh" in out and '"how"' in out and '"f"' in out
        assert "chưa nhận ảnh" in await photo(w, "x1") and not await photo(w, "x1")
        assert "chưa nhận ảnh" in await photo(w, "x2")
        assert "chưa thấy link" in await photo(w, name="voice")
        await w.tap(KH, "f")
        assert "chỉ nhận chữ" in await photo(w)

    run(tmp_path, story)


def test_admin_is_not_told_about_their_own_tap(tmp_path):
    async def story(w):
        other = 901
        w.store.admins = (ADMIN, other)
        await w.deal(KH, GROUP)
        await w.tap(ADMIN, "A:got:1001:5000000")
        assert w.seen(ADMIN).count("Đơn #1001") == 1 and "Khách đã trả đủ" not in w.seen(ADMIN)
        assert "Khách đã trả đủ" in w.seen(other) and "Đã nhận đủ tiền" in w.seen(KH)
        await w.deal(KH, GROUP + "1")
        w.store.money_in("hub:1", 1002, 5_000_000)  # tiền tự vào thì mọi admin đều được báo
        w.tg.calls.clear()
        await w.bot.flush()
        assert "Khách đã trả đủ" in w.seen(ADMIN) and "Khách đã trả đủ" in w.seen(other)

    run(tmp_path, story)
