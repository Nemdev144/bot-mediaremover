"""Khách không được làm việc của admin, không đụng được vào đơn của người khác, và bấm dồn không làm sai tiền."""

import asyncio
import itertools
import json
import sqlite3

import pytest

from mrbot.bot import Bot
from mrbot.commands import ADMIN_HELP, ADMIN_MENU
from mrbot.store import CANCEL, CHECK, DOING, DONE, MORE, QUOTE, REFUND, REFUNDED, WAIT, Store
from tests.test_flow import ADMIN, GROUP, KH, KH2, run

STATES = (QUOTE, WAIT, MORE, CHECK, DOING, DONE, REFUND, REFUNDED, CANCEL)
ADMIN_ACTS = "take done redo no back unseen sug deal keep deny got v ask price reply up upd upw".split()
OWN_ACTS = "o to m c T d dy x xx ok bid rq q g y s".split()
SECRETS = ("Khách đã trả đủ", "Quản trị", "Thống kê", "Khách: ", "ID khách", "Bảng giá", GROUP)


def snapshot(w):
    db = sqlite3.connect(w.cfg.db)
    try:
        tables = ("orders", "payments", "prices", "events", "log", "stars", "ratings", "muted")
        blocked = db.execute("SELECT id, blocked FROM users ORDER BY id").fetchall()
        return [db.execute(f"SELECT * FROM {t}").fetchall() for t in tables], blocked
    finally:
        db.close()


def set_state(w, oid, state):
    paid = {QUOTE: 0, WAIT: 0, CANCEL: 0, MORE: 1000}.get(state, 5_000_000)
    with w.store.tx() as db:
        db.execute(
            "UPDATE orders SET state=?, amount=?, paid=?, v=1, claimed='' WHERE id=?",
            (state, 0 if state == QUOTE else 5_000_000, paid, oid),
        )


@pytest.mark.parametrize("state", STATES)
def test_forged_buttons_change_nothing(tmp_path, state):
    """KH2 tự chế mọi nút: nút admin, và nút của khách nhưng trên đơn của KH."""

    async def story(w):
        await w.say(KH, GROUP)
        set_state(w, 1001, state)
        before = snapshot(w)
        tails = ("1001", "1001:1", "1001:1:group", "1001:5000000", "1001:1000:group")
        forged = [f"A:{act}:{tail}" for act, tail in itertools.product(ADMIN_ACTS, tails)]
        forged += [f"A:ask:{x}:1001:5000000" for x in ("got", "no", "back", "deny", "done")]
        forged += ["A", "A:", "A:home", "A:stats", "A:list:all:0", "A:list:todo:0", "A:table", "A:prices", "A:pt:facebook:group"]
        forged += [f"A:say:{KH}", "A:cast:yes", "A:help"]
        forged += [f"{act}:{tail}" for act, tail in itertools.product(OWN_ACTS, (*tails, "1001:stars:5000000", "1001:bank:5000000"))]
        for data in forged:
            await w.tap(KH2, data)
            seen = w.seen(KH2)
            assert not any(word in seen for word in SECRETS), (data, seen)
            assert not w.seen(KH).replace("ALERT", "").strip() or "ALERT" in seen, data
        assert snapshot(w) == before

    run(tmp_path, story)


def test_admin_commands_are_silent_for_customers(tmp_path):
    names = {word.split()[0] for word in ADMIN_HELP.split("/")[1:]} | {name for name, _ in ADMIN_MENU}

    async def story(w):
        await w.say(KH, GROUP)
        before = snapshot(w)
        for name in sorted(names - {"search"}):
            for text in (f"/{name}", f"/{name} {KH}", f"/{name} xin chào"):
                out = await w.say(KH2, text)
                assert not any(word in out for word in SECRETS), (text, out)
        for text in (
            "#1001",
            "💬 Chờ báo giá",
            "💬 Đang trao đổi",
            "📨 Chờ chốt",
            "🔧 Đang làm",
            "📊 Thống kê",
            "🛠 Đơn cần làm",
            "📋 Tất cả đơn",
            "💰 Bảng giá",
            "/search 1001",
            f"/search {KH}",
            "/search face",
        ):
            out = await w.say(KH2, text)
            assert "facebook.com" not in out and "#1001" not in out.replace('"/search', ""), (text, out)
        assert snapshot(w) == before

    run(tmp_path, story)


@pytest.mark.parametrize("data", ["", ":", "o", "o:", "o:²", "o:" + "9" * 30, "s:1001", "m:1001", "c:1001", "ok:1001:x", "l", "l:zz", "ol:-1", "how:x:y", "mu:", "po:'", "T:1001", "ok:1001:²", "c:1001:bank:x"])  # fmt: skip
def test_broken_buttons_do_not_crash(tmp_path, data):
    async def story(w):
        await w.say(KH, GROUP)
        set_state(w, 1001, WAIT)
        money = w.store.order(1001).paid
        w.tg.wrong.clear()
        await w.tap(KH, data)
        order = w.store.order(1001)
        assert (order.state, order.paid) == (WAIT, money)

    run(tmp_path, story)


def test_blocked_customer_is_shut_out(tmp_path):
    async def story(w):
        await w.say(KH, GROUP)
        await w.say(ADMIN, f"/admin_block {KH}")
        before = snapshot(w)
        for text in ("/start", GROUP + "9", "/don", "xin chào"):
            assert not await w.say(KH, text)
        for data in ("h", "o:1001", "d:1001"):
            assert not await w.tap(KH, data)
        assert snapshot(w) == before
        assert "bỏ chặn" in await w.say(ADMIN, f"/admin_unblock {KH}")
        assert "#1001" in await w.say(KH, "/don")

    run(tmp_path, story)


def test_everyone_presses_at_once(tmp_path):
    """Cùng một lúc: khách huỷ đúng lúc admin đóng đơn hoặc đổi giá, ngân hàng báo trùng, hai lần xác nhận tay, xong và hoàn tiền nhiều lần."""

    async def together(*jobs):
        return await asyncio.gather(*(asyncio.to_thread(*job) for job in jobs))

    async def story(w):
        s = w.store
        for i in range(12):
            await w.say(KH, f"{GROUP}{i}")
            o = s.of_user(KH, 1)[0]
            s.quote(o.id, o.v, 1_000_000, "", 0, ADMIN)
            if i % 3 == 0:
                closing = [(s.deny, o.id, 1, ADMIN), (s.quote, o.id, 1, 2_000_000, "", 0, ADMIN)] * 2
                got = await together(*closing, *[(s.drop, o.id, KH)] * 2)
                assert sum(map(bool, got[:4])) <= 1 and any(got) and s.order(o.id).state in (WAIT, CANCEL)
                continue
            got = await together(
                *[(s.money_in, f"hub:{o.id}", o.id, 1_000_000)] * 4, (s.confirm_money, o.id, 1_000_000, ADMIN), (s.claim, o.id, KH, "bank")
            )
            order = s.order(o.id)
            assert order.state == DOING and got.count("paid") + got.count(True) <= 2
            assert order.paid == sum(r["amount"] for r in payments(w, o.id)), got
            assert sum(map(bool, await together(*[(s.finish, o.id, ADMIN)] * 3, *[(s.refuse, o.id, ADMIN)] * 3))) == 1

    run(tmp_path, story)


def payments(w, oid):
    with w.store.tx() as db:
        return [dict(r) for r in db.execute("SELECT * FROM payments WHERE order_id=?", (oid,))]


def test_only_listed_admins_are_admins(tmp_path):
    from types import SimpleNamespace as N

    bot = Bot(N(admins=(ADMIN,), token="1:x", usdt_rate=0), Store(tmp_path / "a.db"))
    for uid, ok in ((ADMIN, True), (KH, False), (0, False), (-ADMIN, False), (str(ADMIN), False)):
        assert bot.is_admin(N(effective_user=N(id=uid))) is ok


def test_notices_reach_only_the_right_person(tmp_path):
    async def story(w):
        await w.deal(KH, GROUP)
        w.store.money_in("t1", 1001, 5_000_000)
        with w.store.tx() as db:
            to = {(r["kind"], r["chat_id"]) for r in db.execute("SELECT * FROM outbox")}
        assert to == {("user_checking", KH), ("admin_new", ADMIN)}, json.dumps(sorted(to))

    run(tmp_path, story)
