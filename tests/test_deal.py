"""Trao đổi về từng link rồi chốt giá."""

import sqlite3

import pytest
from test_flow import ADMIN, GROUP, KH, KH2, buttons_in, run

from mrbot.catalog import FOREVER
from mrbot.deal import parse_quote
from mrbot.payments import pay_code
from mrbot.store import Store

PAGE = "https://www.facebook.com/ten.trang"


def sent(w, name):
    return [d for n, d in w.tg.calls if n == name]


async def closed(w, price="7tr, 3-10 ngày, BH 30 ngày"):
    await w.say(KH, GROUP)
    await w.tap(ADMIN, "A:price:1001:0")
    assert "Đã gửi khách giá chốt" in await w.say(ADMIN, price)
    return w.seen(KH)


def test_talk_then_close_then_pay(tmp_path):
    async def story(w):
        out = await w.say(KH, GROUP)
        assert "Đã nhận link, đơn #1001" in out and "cứ nhắn vào đây" in out
        assert not await w.say(KH, "giá bao nhiêu <vậy>?")  # như trò chuyện: chỉ thả một dấu nhận
        assert "👌" in str(sent(w, "setMessageReaction"))
        card = w.seen(ADMIN)
        assert "Đang trao đổi" in card and "<b>Khách: giá bao nhiêu &lt;vậy&gt;?</b>" in card
        assert [b.split(":")[1] for b in buttons_in(w, ADMIN)] == ["price", "reply", "ask", "list"]
        await w.tap(ADMIN, "A:reply:1001")
        assert "Đã gửi khách, đơn #1001" in await w.say(ADMIN, "3 triệu nhé")
        assert w.seen(KH).startswith("💬 3 triệu nhé") and not buttons_in(w, KH)
        await w.say(KH, "2tr5 được không")
        assert "Khách: giá bao nhiêu &lt;vậy&gt;?\nBạn: 3 triệu nhé\n<b>Khách: 2tr5 được không</b>" in w.seen(ADMIN)
        assert "Chốt đơn #1001" in await w.tap(ADMIN, "A:price:1001:0")
        assert "2.500.000đ" in await w.say(ADMIN, "2tr5, 5 ngày, BH 7 ngày")
        out = w.seen(KH)
        for part in ("giá chốt 2.500.000đ", "⏱ 5 ngày · 🛡 Bảo hành: 7 ngày", "hoàn 100%", "m:1001:bank", "⭐ 7.400 sao", "q:1001"):
            assert part in out, part
        assert pay_code(1001) in await w.tap(KH, "m:1001:bank") and sent(w, "sendPhoto")
        w.store.money_in("hub:1", 1001, 2_500_000)
        w.tg.calls.clear()
        await w.bot.flush()
        assert "Đã nhận đủ tiền đơn #1001" in w.seen(KH) and "Dự kiến xong trước" in w.seen(KH)
        assert "Khách: 2tr5 được không\n🤝 Bạn chốt 2.500.000đ" in w.seen(ADMIN)
        assert "Khách đã trả đủ 2.500.000đ" in w.seen(ADMIN) and "Đang làm" in w.seen(ADMIN) and "Xong trước" in w.seen(ADMIN)
        assert [b.split(":")[1] for b in buttons_in(w, ADMIN)] == ["ask", "ask", "reply", "list"]
        await w.say(KH, "tới đâu rồi")
        assert "“tới đâu rồi”" in w.seen(ADMIN) and "2tr5" not in w.seen(ADMIN)  # câu đã trả lời bằng giá chốt thì thôi

    run(tmp_path, story, stars_rate=338)


def test_close_again_with_a_new_price(tmp_path):
    async def story(w):
        await closed(w)
        await w.tap(ADMIN, "A:price:1001:1")
        await w.say(ADMIN, "6tr")  # chỉ gõ giá thì thời gian và bảo hành giữ như cũ
        assert "6.000.000đ" in w.seen(KH) and "3-10 ngày" in w.seen(KH) and "30 ngày" in w.seen(KH)
        assert "ALERT" in await w.tap(ADMIN, "A:price:1001:1") and "ALERT" in await w.tap(ADMIN, "A:deny:1001:1")
        assert "ALERT" in await w.tap(KH, "c:1001:bank:7000000")
        # Khách lỡ chuyển theo mã QR cũ: tiền vẫn vào đơn.
        assert w.store.money_in("t", 1001, 5_000_000) == "short"
        await w.bot.flush()
        assert "còn thiếu <b>1.000.000đ" in w.seen(KH)

    run(tmp_path, story)


def test_price_is_locked_once_customer_says_paid(tmp_path):
    async def story(w):
        await closed(w)
        await w.tap(ADMIN, "A:price:1001:1")  # admin đang gõ giá mới thì khách báo đã chuyển
        await w.tap(KH, "c:1001:bank:7000000")
        assert "giá chưa gửi" in await w.say(ADMIN, "9tr") and w.store.order(1001).amount == 7_000_000
        assert "A:price" not in await w.tap(ADMIN, "A:v:1001") and "A:deny" not in w.seen(ADMIN)
        assert not w.store.deny(1001, 1, ADMIN)

    run(tmp_path, story)


def test_bad_price(tmp_path):
    async def story(w):
        await w.say(KH, GROUP)
        await w.tap(ADMIN, "A:price:1001:0")
        assert "Chưa hiểu giá" in await w.say(ADMIN, "mắc lắm")
        assert "Đã gửi khách giá chốt" in await w.say(ADMIN, "2tr")

    run(tmp_path, story)


def test_suggested_prices(tmp_path):
    async def story(w):
        await w.say(KH, PAGE)  # có thể là cá nhân hoặc Fanpage
        assert "mở link xem trước" in w.seen(ADMIN)
        out = await w.tap(ADMIN, "A:price:1001:0")
        assert "A:sug:1001:0:me" in out and "A:sug:1001:0:page" in out
        assert "ALERT" in await w.tap(ADMIN, "A:sug:1001:0:group")
        out = await w.tap(ADMIN, "A:sug:1001:0:page")
        assert "Facebook · Fanpage" in out and "mở link xem trước" not in out and "3.000.000đ" in w.seen(KH)
        assert "ALERT" in await w.tap(ADMIN, "A:sug:1001:0:me")  # admin thứ hai bấm sau
        assert w.store.order(1001).amount == 3_000_000

    run(tmp_path, story)


def test_not_closed(tmp_path):
    async def story(w):
        await w.say(KH, GROUP)
        assert "Không chốt đơn này?" in await w.tap(ADMIN, "A:ask:deny:1001:0")
        await w.tap(ADMIN, "A:deny:1001:0")
        assert "chưa chốt được" in w.seen(KH) and "Đã huỷ" in await w.tap(KH, "o:1001")
        await w.deal(KH, GROUP + "1")
        assert "Đã huỷ" in await w.tap(ADMIN, "A:deny:1002:1")  # đã chốt mà khách im lặng thì vẫn đóng được
        await w.deal(KH, GROUP + "2")
        assert "ALERT" in await w.tap(KH2, "d:1003")
        assert "Huỷ đơn #1003?" in await w.tap(KH, "d:1003") and w.store.order(1003).state == "wait"
        assert "Đã huỷ" in await w.tap(KH, "dy:1003:1") and "Khách không làm nữa" in w.seen(ADMIN)
        # Huỷ trước khi admin trả lời gì thì không làm phiền; đang nói dở thì có báo.
        await w.say(KH, GROUP + "3")
        await w.tap(KH, "d:1004")
        assert w.seen(ADMIN) == ""
        await w.say(KH, GROUP + "4")
        w.store.reply(1005, ADMIN, "chào bạn")
        await w.tap(KH, "d:1005")
        assert "Khách không làm nữa" in w.seen(ADMIN)

    run(tmp_path, story)


def test_words_go_to_the_right_order(tmp_path):
    async def story(w):
        await w.say(KH, GROUP + "1")
        await w.say(KH, GROUP + "2")
        assert "về đơn nào" in await w.say(KH, "cái này gấp") and {"to:1001", "to:1002", "to:0"} <= set(buttons_in(w, KH))
        await w.say(KH, "giúp mình nhé")
        assert not w.store.events(1001, ("ask",), 9) and not w.store.events(1002, ("ask",), 9)
        assert "ALERT" in await w.tap(KH2, "to:1001")
        assert "Đã gửi, đơn #1001" in await w.tap(KH, "to:1001") and "cái này gấp giúp mình nhé" in w.seen(ADMIN)
        assert "ALERT" in await w.tap(KH, "to:1002")  # bấm nút của câu đã gửi
        assert "Đã gửi, đơn #1001" in await w.say(KH, "nói tiếp")  # đang nói về đơn nào thì vào đơn đó
        w.store.reply(1002, ADMIN, "link này 2 triệu")
        await w.bot.flush()
        assert "Đơn #1002" in w.seen(KH) and "q:1002" in buttons_in(w, KH)
        assert "về đơn nào" in await w.say(KH, "ok")  # hai đơn cùng lúc thì phải hỏi
        await w.tap(KH, "to:0")
        assert f"A:say:{KH}" in w.seen(ADMIN)

    run(tmp_path, story)


def test_new_link_makes_the_next_words_unclear(tmp_path):
    async def story(w):
        await w.say(KH, GROUP + "1")
        await w.say(KH, "xem giúp")
        await w.say(KH, GROUP + "2")
        assert "về đơn nào" in await w.say(KH, "cái này gấp hơn")

    run(tmp_path, story)


def test_many_links_at_once(tmp_path):
    async def story(w):
        out = await w.say(KH, f"gỡ gấp giúp <mình>\n{GROUP}1 {PAGE}\nhttps://facebook.com/")
        assert "Đã nhận 2 link" in out and "1 link là trang chung" in out and {"o:1001", "o:1002"} <= set(buttons_in(w, KH))
        assert w.seen(ADMIN).count("Link mới") == 2 and "gỡ gấp giúp &lt;mình&gt;" in w.seen(ADMIN)
        out = await w.say(KH, " ".join(f"{GROUP}{i}" for i in range(20, 33)))
        assert "Đã nhận 10 link" in out and "tối đa 10 link" in out
        assert "Link này đã có đơn" in await w.say(KH, GROUP + "1 nhanh nhé")
        assert "Đơn #1001 · Đang trao đổi" in w.seen(ADMIN) and "nhanh nhé" in w.seen(ADMIN)
        for i in range(3):
            await w.say(KH, " ".join(f"{GROUP}77{i}{j}" for j in range(10)))
        assert "hơi nhiều đơn" in w.seen(KH) and w.store.stats()["quote"] == 40

    run(tmp_path, story)


def test_slow_reply_alert(tmp_path):
    async def story(w):
        async def check():
            w.tg.calls.clear()
            w.bot.slow()
            await w.bot.flush()
            return w.seen(ADMIN)

        def later():
            with w.store.tx() as db:
                db.execute("UPDATE orders SET asked=asked-1900 WHERE asked>0")
                db.execute("UPDATE events SET at=at-1900")

        await w.say(KH, GROUP)
        await w.say(KH, GROUP + "1")
        assert await check() == ""
        later()
        assert "2 đơn có khách đang chờ trả lời" in await check()
        assert await check() == ""
        w.store.reply(1001, ADMIN, "chào bạn")
        w.store.quote(1002, 0, 5_000_000, "", 0, ADMIN)
        later()
        assert await check() == ""  # trả lời rồi thì không giục nữa
        w.store.ask(1002, KH, "bớt chút nhé")
        w.store.ask(1002, KH, "bạn ơi")
        later()
        out = await check()  # đã chốt giá mà khách hỏi thêm vẫn được nhắc
        assert "1 đơn có khách" in out and "A:v:1002" in out

    run(tmp_path, story)


def test_payment_reminder(tmp_path):
    async def story(w):
        async def nudge():
            w.tg.calls.clear()
            with w.store.tx() as db:
                db.execute("UPDATE orders SET updated=updated-4*3600")
            w.store.remind(3 * 3600)
            await w.bot.flush()
            return w.seen(KH)

        await w.say(KH, GROUP)
        assert await nudge() == ""  # đang trao đổi thì không nhắc khách
        w.store.quote(1001, 0, 5_000_000, "", 0, ADMIN)
        await w.bot.flush()
        out = await nudge()
        assert "vẫn đang chờ thanh toán: 5.000.000đ" in out and "m:1001:bank" in out and "mu:1" in out
        assert await nudge() == ""

    run(tmp_path, story)


@pytest.mark.parametrize("hour", [3, 12, 23])
def test_same_promise_and_reminder_day_and_night(tmp_path, monkeypatch, hour):
    async def story(w):
        now = 1798160400 - 8 * 3600 + hour * 3600  # ngày 25/12/2026, giờ Việt Nam
        monkeypatch.setattr("time.time", lambda: now)
        out = await w.say(KH, GROUP)
        assert "thường trả lời trong 30 phút" in out and "8h" not in out
        w.bot.slow()
        assert not w.store.notices()
        now += 16 * 60
        w.bot.slow()
        await w.bot.flush()
        assert "1 đơn có khách đang chờ trả lời" in w.seen(ADMIN)

    run(tmp_path, story)


@pytest.mark.parametrize(
    "text,want",
    [
        ("7tr", (7_000_000, "cũ", 9)),
        ("7tr, 3-10 ngày", (7_000_000, "3-10 ngày", 9)),
        ("7tr, 3-10 ngày, BH 30 ngày", (7_000_000, "3-10 ngày", 30)),
        ("7tr, không BH", (7_000_000, "cũ", 0)),
        ("7tr, BH 0", (7_000_000, "cũ", 0)),
        ("1,5tr, BH vĩnh viễn", (1_500_000, "cũ", FOREVER)),
    ],
)
def test_typed_quote(text, want):
    assert parse_quote(text, (1, "cũ", 9)) == want


@pytest.mark.parametrize("text", ["", "bỏ", "abc", "5k", "7tr, BH mãi", "không BH"])
def test_bad_typed_quote(text):
    with pytest.raises(ValueError):
        parse_quote(text)


def test_orders_of_the_bargaining_version(tmp_path):
    """Đơn của bản trước, mở bằng bản mới: không mất tiền, không mất đơn, chạy lại nhiều lần vẫn vậy."""

    async def story(w):
        for i in range(8):
            await w.say(KH, f"{GROUP}{i}")
        old = {1001: ("quote", 0, 0, 0), 1002: ("quote", 7, 5, 0), 1003: ("offer", 7, 0, 0), 1004: ("wait", 7, 0, 0)}
        old |= {1005: ("new", 7, 0, 7), 1006: ("doing", 7, 0, 7), 1007: ("done", 7, 0, 7), 1008: ("refunded", 7, 0, 7)}
        with w.store.tx() as db:
            db.execute("ALTER TABLE orders ADD COLUMN bid INTEGER NOT NULL DEFAULT 0")
            db.execute("ALTER TABLE orders ADD COLUMN quoted REAL NOT NULL DEFAULT 0")
            for oid, (state, amount, bid, paid) in old.items():
                values = (state, amount * 1_000_000, bid * 1_000_000, paid * 1_000_000, paid * 1_000_000 if state == "refunded" else 0, oid)
                db.execute("UPDATE orders SET state=?, amount=?, bid=?, paid=?, back=? WHERE id=?", values)
            db.execute("INSERT INTO events(order_id,kind,at) VALUES(1005,'new',strftime('%s','now'))")
            for name in ("cards", "returns"):
                db.execute(f"DROP TABLE {name}")
            db.execute("PRAGMA user_version=0")
        for _ in range(2):
            w.store = w.bot.store = Store(w.store.path, w.store.admins)
            got = {o.id: (o.state, o.amount) for o in w.store.of_user(KH, 20)}
            want = {1001: ("quote", 0), 1002: ("quote", 0), 1003: ("wait", 7_000_000), 1005: ("doing", 7_000_000)}
            assert want.items() <= got.items() and got[1008] == ("refunded", 7_000_000)
        assert w.store.report()["back"] == 7_000_000 and w.store.report()["closed"] == 1
        with w.store.tx() as db:
            db.execute("UPDATE orders SET asked=asked-9999 WHERE asked>0")
        w.store.slow_quotes(900)
        assert w.store.notices()[-1]["data"] == "[1001, 1002]"  # đơn đã qua bước đó thì không bị giục
        for data in ("ok:1003:1", "bid:1003:1", "rq:1003", "dy:1003:0"):
            assert "ALERT" in await w.tap(KH, data), data
        for data in ("A:take:1005", "A:deal:1002:0", "A:keep:1002:0", "A:up:1005"):
            assert "ALERT" in await w.tap(ADMIN, data), data
        assert "Hoàn thành" in await w.tap(ADMIN, "A:v:1005") and "m:1003:bank" in await w.tap(KH, "o:1003")

    run(tmp_path, story)


def test_new_database_has_no_leftover_columns(tmp_path):
    Store(tmp_path / "n.db")
    db = sqlite3.connect(tmp_path / "n.db")
    names = {r[1] for r in db.execute("PRAGMA table_info(orders)")}
    db.close()
    assert not names & {"bid", "quoted"}


def test_web_price_is_only_a_reference(tmp_path):
    """Giá trên website chỉ hiện cho admin khi chưa chốt; khách không thấy và không có nút nào gửi giá đó đi."""

    async def story(w):
        out = await w.say(KH, GROUP)
        assert "Tham khảo" not in out and "5.000.000" not in out
        assert "📌 Tham khảo trên web: từ 5.000.000đ, 2-14 ngày làm việc" in w.seen(ADMIN)
        w.store.set_prices({("facebook", k): (None, "", 0) for k in ("me", "page", "group", "post")})
        await w.tap(ADMIN, "A:price:1001:0")
        assert not [b for b in buttons_in(w, ADMIN) if b.startswith("A:sug")]
        w.store.quote(1001, 0, 7_000_000, "", 0, ADMIN)
        assert "Tham khảo" not in await w.tap(ADMIN, "A:v:1001")

        await w.say(KH, PAGE)  # có thể là trang cá nhân hoặc Fanpage
        seen = w.seen(ADMIN)
        assert "• Facebook cá nhân: 1.000.000 – 3.000.000đ" in seen and "• Fanpage: từ 3.000.000đ" in seen
        await w.say(KH, "https://www.youtube.com/watch?v=dQw4w9WgXcQ")  # website chưa có giá
        assert "Link mới" in w.seen(ADMIN) and "Tham khảo" not in w.seen(ADMIN)

    run(tmp_path, story)
