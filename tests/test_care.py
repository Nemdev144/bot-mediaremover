"""Hỏi đáp trong đơn, cập nhật tiến độ, báo xong, đánh giá và nhắc thanh toán."""

import pytest
from test_flow import ADMIN, GROUP, KH, KH2, buttons_in, run

from mrbot.care import web_link
from mrbot.store import WAIT


async def doing(w):
    await w.deal(KH, GROUP)
    w.store.money_in("t", 1001, 5_000_000)
    w.store.approve(1001, ADMIN)
    await w.bot.flush()


def later(w, seconds):
    """Lùi giờ của đơn để giả như đã trôi qua một lúc."""
    with w.store.tx() as db:
        db.execute("UPDATE orders SET updated=updated-?", (seconds,))


def test_questions_go_straight_to_the_admin(tmp_path):
    async def story(w):
        await doing(w)
        assert "t.me/hotro?text=" in await w.tap(KH, "o:1001") and "1001" in w.seen(KH).split("?text=")[1]
        # Bot không chuyển lời giữa hai bên: khách gõ chữ thì được chỉ sang admin.
        assert "nhắn thẳng admin" in await w.say(KH, "khi nào xong?") and "t.me/hotro" in w.seen(KH)
        assert w.seen(ADMIN) == "" and not w.store.events(1001, ("ask",), 9)
        for old in ("q:1001", "f", "to:1001"):  # nút hỏi đáp của bản trước
            assert "t.me/hotro" in await w.tap(KH, old), old
        # Admin vẫn gửi tin được, khách muốn trả lời thì mở thẳng Telegram của admin.
        assert "nhắn thẳng tài khoản admin" in await w.tap(ADMIN, "A:reply:1001")
        assert "Đã gửi khách" in await w.say(ADMIN, "Dự kiến <3> ngày")
        assert "Dự kiến &lt;3&gt; ngày" in w.seen(KH) and "t.me/hotro" in w.seen(KH) and str(ADMIN) not in w.seen(KH)
        assert "Bạn: Dự kiến" in w.seen(ADMIN) or "Bạn: Dự kiến" in await w.tap(ADMIN, "A:v:1001")

    run(tmp_path, story, support="@hotro")


def test_done_still_visible_and_redo(tmp_path):
    async def story(w):
        await doing(w)
        assert "ALERT" in await w.tap(KH, "g:1001")  # chưa xong thì chưa báo được
        await w.tap(ADMIN, "A:done:1001")
        out = w.seen(KH)
        assert "tự kiểm tra" in out and f'"url": "{GROUP}"' in out and "g:1001" in out and "y:1001" in out and "s:1001:5" not in out
        assert "ALERT" in await w.tap(KH2, "g:1001")
        assert "trong 24 giờ" in await w.tap(KH, "g:1001")
        assert "vẫn còn hoặc hiện lại" in w.seen(ADMIN)
        assert "ALERT" in await w.tap(KH, "g:1001")
        assert "A:redo:1001" in await w.tap(ADMIN, "A:v:1001")
        await w.tap(ADMIN, "A:redo:1001")
        assert "đang được xử lý" in w.seen(KH)
        assert w.store.rate(1001, KH, 5) is None  # đang làm lại thì chưa chấm
        await w.tap(ADMIN, "A:done:1001")
        assert "trong 24 giờ" in await w.tap(KH, "g:1001")  # lần xong mới, được báo lại

    run(tmp_path, story)


def test_rating(tmp_path):
    async def story(w):
        await doing(w)
        await w.tap(ADMIN, "A:done:1001")
        for bad in ("s:1001:0", "s:1001:9", "s:1001"):
            assert "ALERT" in await w.tap(KH, bad)
        assert "ALERT" in await w.tap(KH2, "s:1001:1")
        assert "Cảm ơn" in await w.tap(KH, "s:1001:2")
        assert "được 2 ⭐" in w.seen(ADMIN)
        await w.say(KH, "Chờ hơi lâu")
        assert "Chờ hơi lâu" in w.seen(ADMIN)
        assert "ALERT" in await w.tap(KH, "s:1001:5")
        assert "2,0/5 (1 lượt)" in await w.say(ADMIN, "/stats")
        w.store.reopen(1001, ADMIN)
        await w.tap(ADMIN, "A:done:1001")
        assert "s:1001:5" not in await w.tap(KH, "y:1001")  # đã chấm rồi thì không hỏi lại

    run(tmp_path, story)


def test_new_link_instead_of_a_comment(tmp_path):
    async def story(w):
        await doing(w)
        await w.tap(ADMIN, "A:done:1001")
        await w.tap(KH, "s:1001:5")
        assert "đơn #1002" in await w.say(KH, GROUP + "5")

    run(tmp_path, story)


def test_payment_reminder(tmp_path):
    async def story(w):
        async def nudge():
            w.tg.calls.clear()
            w.store.remind(3 * 3600)
            await w.bot.flush()
            return w.seen(KH)

        await w.deal(KH, GROUP)
        assert await nudge() == ""
        await w.deal(KH, GROUP + "2")
        later(w, 3 * 3600 + 5)
        out = await nudge()
        assert "Đơn #1002 đang chờ bạn quyết định" in out and "#1001" not in out  # nhiều đơn chỉ nhắc một
        assert "mu:1" in buttons_in(w, KH)
        assert await nudge() == ""
        assert "không nhắc" in await w.tap(KH, "mu:1")
        await w.deal(KH, GROUP + "3")
        later(w, 3 * 3600 + 5)
        assert await nudge() == ""
        assert "bật lại" in await w.tap(KH, "mu:0")
        assert "#1003" in await nudge()
        # Vừa xếp lời nhắc thì khách trả tiền: không được gửi nữa.
        await w.deal(KH, GROUP + "4")
        later(w, 3 * 3600 + 5)
        w.store.remind(3 * 3600)
        w.store.money_in("x", 1004, 5_000_000)
        w.tg.calls.clear()
        await w.bot.flush()
        assert "vẫn đang chờ" not in w.seen(KH)
        # Đơn quá cũ thì thôi.
        await w.deal(KH, GROUP + "6")
        later(w, 30 * 3600)
        assert await nudge() == "" and w.store.order(1005).state == WAIT

    run(tmp_path, story)


def test_one_broken_notice_does_not_block_the_rest(tmp_path):
    async def story(w):
        await w.deal(KH, GROUP)
        with w.store.tx() as db:
            db.execute("INSERT INTO outbox(chat_id,kind,order_id) VALUES(?,'user_khong_co',1001)", (KH,))
        w.tg.calls.clear()
        w.store.money_in("t", 1001, 5_000_000)
        await w.bot.flush()
        assert "Tiền đơn #1001 đã vào" in w.seen(KH)

    run(tmp_path, story)


@pytest.mark.parametrize("link,ok", [("https://a.vn/b?c=1", True), ("https://a.vn/đ", False), ("ftp://a.vn", False), ("https://[x", False)])
def test_link_button(link, ok):
    assert web_link(link) is ok


def test_old_database_gets_the_new_tables(tmp_path):
    import sqlite3

    from mrbot.store import Store

    path = tmp_path / "old.db"
    Store(path)
    with sqlite3.connect(path) as db:
        for name in ("events", "ratings", "muted"):
            db.execute(f"DROP TABLE {name}")
    assert Store(path).report()["ratings"] == 0
