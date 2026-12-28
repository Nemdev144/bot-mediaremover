"""Bảo hành, cam kết hoàn tiền, xoá dữ liệu khách, và nhiều người bấm cùng lúc."""

import random
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from test_flow import ADMIN, GROUP, KH, KH2, one_of_each, run

from mrbot.catalog import FOREVER, parse_price, parse_table
from mrbot.store import DAY, Store


def shift(w, days, order=1001):
    """Lùi mọi mốc giờ của đơn và khách, như thể đã qua chừng ấy ngày."""
    with w.store.tx() as db:
        gap = days * DAY
        db.execute(
            "UPDATE orders SET updated=updated-?, created=created-?, until=CASE WHEN until>0 THEN until-? ELSE 0 END WHERE id=?",
            (gap,) * 3 + (order,),
        )
        for sql in ("UPDATE events SET at=at-?", "UPDATE log SET at=at-?", "UPDATE users SET seen=seen-?", "UPDATE payments SET at=at-?"):
            db.execute(sql, (gap,))


async def done(w, days=30):
    await w.deal(KH, GROUP, days=days)
    w.store.money_in("t", 1001, 5_000_000, "noi dung ngan hang")
    w.store.ask(1001, KH, "chuyện riêng")
    w.store.finish(1001, ADMIN)
    w.tg.calls.clear()
    await w.bot.flush()
    return w.seen(KH)


@pytest.mark.parametrize(
    "text,want",
    [
        ("5tr, 2-14 ngày, BH 30 ngày", (5_000_000, "2-14 ngày", 30)),
        ("1,5tr, bảo hành 7", (1_500_000, "", 7)),
        ("500k; BH vĩnh viễn; 1-48 giờ", (500_000, "1-48 giờ", FOREVER)),
        ("500k", (500_000, "", 0)),
        ("bỏ", (None, "", 0)),
    ],
)
def test_price_with_warranty(text, want):
    assert parse_price(text) == want


@pytest.mark.parametrize("text", ["500k, BH", "500k, BH mãi", "500k, bh 0", "500k, bh 9999"])
def test_bad_warranty_is_refused(text):
    with pytest.raises(ValueError):
        parse_price(text)


def test_price_table_round_trip(tmp_path):
    """Bảng bot đưa ra, dán lại y nguyên thì giá không đổi."""

    async def story(w):
        w.store.set_prices({("facebook", "me"): (1_000_000, "1-72 giờ", 7), ("tiktok", "vid"): (900_000, "", FOREVER)})
        before = w.store.prices()
        await w.tap(ADMIN, "A:table")
        import html

        text = next(d["text"] for _, d in w.tg.calls if "<pre>" in d.get("text", ""))
        table, wrong = parse_table(html.unescape(text.split("<pre>")[1].split("</pre>")[0]))
        assert not wrong and table == before

    run(tmp_path, story)


def test_promise_before_paying(tmp_path):
    async def story(w):
        await w.say(KH, GROUP + "?x=" + "a" * 600)
        w.store.quote(1001, 0, 5_000_000, "2-14 ngày", 30, ADMIN)
        out = await w.tap(KH, "o:1001")
        assert "Bảo hành: 30 ngày" in out and "hoàn 100%" in out
        assert "không hứa chắc" in await w.tap(KH, "po")
        assert "mật khẩu" in await w.say(KH2, "/start")

    run(tmp_path, story)


def test_warranty_after_done(tmp_path):
    async def story(w):
        assert "Bảo hành đến" in await done(w)
        assert "Bảo hành đến" in await w.tap(ADMIN, "A:v:1001")
        shift(w, 29)
        assert "g:1001" in await w.tap(KH, "o:1001")
        assert "trong 24 giờ" in await w.tap(KH, "g:1001")
        assert "Bảo hành đến" in w.seen(ADMIN)
        assert "g:1001" not in await w.tap(KH, "o:1001")  # đã báo rồi
        w.store.reopen(1001, ADMIN)
        w.store.finish(1001, ADMIN)
        await w.bot.flush()
        shift(w, 31)
        assert "g:1001" not in await w.tap(KH, "o:1001")
        assert "ALERT" in await w.tap(KH, "g:1001")

    run(tmp_path, story)


def test_lifetime_and_none(tmp_path):
    async def story(w):
        assert "vĩnh viễn" in await done(w, FOREVER)
        shift(w, 400)
        assert w.store.clean() == 0 and "g:1001" in await w.tap(KH, "o:1001")

    run(tmp_path, story)


def test_no_warranty(tmp_path):
    async def story(w):
        out = await done(w, 0)
        assert "Bảo hành" not in out and "g:1001" in out

    run(tmp_path, story)


def raw(w):
    """Toàn bộ byte của kho dữ liệu, để chắc chữ đã xoá không còn nằm lại."""
    with sqlite3.connect(w.store.path) as db:
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    db.close()
    with open(w.store.path, "rb") as f:
        return f.read().decode("utf-8", "ignore")


def test_data_is_deleted_14_days_after_the_warranty(tmp_path):
    async def story(w):
        await done(w)
        w.store.rate(1001, KH, 2)
        w.store.rate_words(1001, KH, "góp ý riêng")
        await w.bot.flush()
        shift(w, 43)
        assert w.store.clean() == 0 and w.store.order(1001).link  # 30 + 14 = 44
        assert "groups/123456" in raw(w) and "chuyện riêng" in raw(w)
        shift(w, 2)
        assert w.store.clean() == 1 and w.store.clean() == 0
        left = raw(w)
        for secret in ("groups/123456", "chuyện riêng", "góp ý riêng", "noi dung ngan hang", "U<11>"):
            assert secret not in left, secret
        assert w.store.stats()["total"] == 5_000_000  # tiền vẫn còn để thống kê
        assert "đã được xoá" in await w.tap(KH, "o:1001")
        assert "đã xoá theo thời hạn" in await w.tap(ADMIN, "A:v:1001") and "A:redo" not in w.seen(ADMIN)
        assert "ALERT" in await w.tap(KH, "g:1001")
        assert "#1001" in await w.say(KH, "/don")
        await w.tap(KH, "q:1001")
        assert "Đã gửi" in await w.say(KH, "hỏi thêm")  # câu hỏi mới cũng được dọn sau
        shift(w, 15)
        assert w.store.clean() == 1

    run(tmp_path, story)


def test_open_money_and_work_are_never_deleted(tmp_path):
    async def story(w):
        ids = await one_of_each(w)
        with w.store.tx() as db:
            db.execute("UPDATE orders SET updated=updated-100*86400")
        w.store.clean()
        for name in ("part", "claimed", "doing", "refund"):
            assert w.store.order(ids[name]).link, name
        for name in ("cancel", "done", "refunded", "wait"):
            assert not w.store.order(ids[name]).link, name
        assert w.store.order(ids["wait"]).state == "cancel"
        # Khách chuyển tiền theo mã rất cũ: không mất tiền, admin vẫn được báo.
        w.store.money_in("cu", ids["wait"], 5_000_000)
        w.tg.calls.clear()
        await w.bot.flush()
        assert "Khách đã trả đủ" in w.seen(ADMIN) and "hỏi khách" in w.seen(ADMIN)

    run(tmp_path, story)


def test_customer_deletes_their_own_data(tmp_path):
    async def story(w):
        await done(w)
        await w.deal(KH, GROUP + "7")
        w.store.money_in("z", 1002, 5_000_000)
        await w.deal(KH2, GROUP + "8")
        assert "w" in await w.say(KH, "/chinhsach")
        assert "không còn bảo hành" in await w.tap(KH, "w") and w.store.order(1001).link
        assert "Còn 1 đơn" in await w.tap(KH, "w:1")
        assert not w.store.order(1001).link and w.store.order(1002).link
        assert w.store.order(1003).link  # đơn của khách khác

    run(tmp_path, story)


def test_late_refund_alert(tmp_path):
    async def story(w):
        await w.deal(KH, GROUP)
        w.store.money_in("t", 1001, 5_000_000)
        w.store.refuse(1001, ADMIN)
        w.store.late_refunds(8 * 3600)  # vừa mới chờ hoàn thì chưa tính trễ
        w.tg.calls.clear()
        await w.bot.flush()
        assert "chờ hoàn tiền" not in w.seen(ADMIN) and "nhắn thẳng admin" in w.seen(KH)
        shift(w, 1)
        for want in (True, False):
            w.store.late_refunds(8 * 3600)
            w.tg.calls.clear()
            await w.bot.flush()
            assert ("chờ hoàn tiền" in w.seen(ADMIN)) is want

    run(tmp_path, story)


def test_database_of_the_previous_version(tmp_path):
    path = tmp_path / "old.db"
    with sqlite3.connect(path) as db:
        db.executescript("""
        CREATE TABLE users(id INTEGER PRIMARY KEY, lang TEXT NOT NULL DEFAULT 'vi', name TEXT NOT NULL DEFAULT '', username TEXT NOT NULL DEFAULT '', blocked INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE prices(platform TEXT, key TEXT, amount INTEGER NOT NULL CHECK(amount>0), eta TEXT NOT NULL DEFAULT '', PRIMARY KEY(platform,key));
        CREATE TABLE orders(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, state TEXT NOT NULL, platform TEXT NOT NULL, key TEXT, may TEXT NOT NULL,
          link TEXT NOT NULL, sure INTEGER NOT NULL, note TEXT NOT NULL DEFAULT '', amount INTEGER NOT NULL DEFAULT 0, eta TEXT NOT NULL DEFAULT '',
          paid INTEGER NOT NULL DEFAULT 0, claimed TEXT NOT NULL DEFAULT '', refund_to TEXT NOT NULL DEFAULT '', created REAL NOT NULL, updated REAL NOT NULL);
        INSERT INTO users(id,name) VALUES(5,'Cũ'); INSERT INTO prices VALUES('facebook','me',1000000,'x');""")
        db.execute(
            "INSERT INTO orders(user_id,state,platform,key,may,link,sure,amount,paid,created,updated) VALUES(5,'doing','facebook','me','[]','L',1,9,9,?,?)",
            (time.time(),) * 2,
        )
    db.close()
    for _ in range(2):
        store = Store(path)
        assert store.prices()["facebook", "me"] == (1_000_000, "x", 0)
        store.clean()
        assert store.user(5)["name"] == "Cũ"
    assert store.finish(1, 9).until == 0


def test_many_people_at_once(tmp_path):
    """Bấm ngẫu nhiên cùng lúc từ nhiều luồng: tiền không được lệch, đơn không được nhảy trạng thái sai."""
    from mrbot.links import find_links, recognise

    store = Store(tmp_path / "r.db", (ADMIN,))
    ids = []
    for i in range(6):
        store.set_lang(100 + i, "vi")
        found = recognise(find_links(f"{GROUP}{i}")[0])
        ids.append(store.add(100 + i, found)[0].id)

    def press(r, oid, uid):
        v = store.order(oid).v - (r.random() < 0.2)  # đôi khi bấm nút của báo giá cũ
        actions = [
            lambda: store.quote(oid, v, r.choice((4_000_000, 5_000_000)), "", 30, ADMIN),
            lambda: store.quote(oid, v, 5_000_000, "", 30, ADMIN),
            lambda: store.deny(oid, v, ADMIN) if r.random() < 0.2 else None,
            lambda: store.ask(oid, uid, "hỏi"),
            lambda: store.reply(oid, ADMIN, "trả lời"),
            lambda: store.star_paid(f"s{r.randrange(40)}", oid, uid, 10, store.order(oid).left or 1),
            lambda: store.money_in(f"{r.randrange(40)}", oid, 2_500_000),
            lambda: store.confirm_money(oid, store.order(oid).left, ADMIN),
            lambda: store.claim(oid, uid, "bank"),
            lambda: store.unclaim(oid, ADMIN),
            lambda: store.finish(oid, ADMIN),
            lambda: store.again(oid, uid),
            lambda: store.reopen(oid, ADMIN),
            lambda: store.refuse(oid, ADMIN),
            lambda: store.cancel(oid, uid),
            lambda: store.drop(oid, uid),
            lambda: store.clean(),
            lambda: store.rate(oid, uid, 5),
        ]
        r.choice(actions)()

    def work(seed):
        r = random.Random(seed)
        for _ in range(45):
            oid = r.choice(ids)
            press(r, oid, 100 + ids.index(oid))

    with ThreadPoolExecutor(8) as pool:
        list(pool.map(work, range(8)))
    with store.tx() as db:
        for oid in ids:
            order = store._get(db, oid)
            money = db.execute("SELECT coalesce(sum(amount),0) FROM payments WHERE order_id=?", (oid,)).fetchone()[0]
            assert order.paid == money, oid
            if order.state in ("doing", "done"):
                assert order.paid >= order.amount
            if order.state == "quote":
                assert not order.paid and not order.claimed
            if order.state in ("wait", "more"):
                assert order.paid < order.amount
            assert order.link
