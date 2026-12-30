"""API nội bộ cho web admin, và đăng nhập web bằng nút trong bot."""

import asyncio
import http.client
import json
import re
import secrets
import socket
import sys
import time

import pytest
from test_flow import ADMIN, GROUP, KH, KH2, buttons_in, run

from mrbot.config import Settings
from mrbot.web import Web, sign

KEY = "k" * 40
CFG = {"web_secret": KEY, "web_listen": "127.0.0.1:0", "web_url": "https://example.org"}


class Client:
    def __init__(self, w):
        self.web = Web(w.bot, asyncio.get_running_loop())
        self.unix = w.cfg.web_listen[5:] if w.cfg.web_listen.startswith("unix:") else ""

    def send(self, method, path, data=None, key=KEY, at=None, nonce=None):
        body = b"" if data is None else json.dumps(data).encode()
        stamp, nonce = str(int(at or time.time())), nonce or secrets.token_hex(12)
        if self.unix:
            link = http.client.HTTPConnection("bot", timeout=30)
            link.sock = socket.socket(socket.AF_UNIX)
            link.sock.connect(self.unix)
        else:
            link = http.client.HTTPConnection(*self.web.server.server_address, timeout=30)
        headers = {"X-Web-Time": stamp, "X-Web-Nonce": nonce, "X-Web-Signature": sign(key, stamp, nonce, method, path, body)}
        link.request(method, path, body or None, headers)
        reply = link.getresponse()
        out = reply.status, json.loads(reply.read())
        link.close()
        return out

    async def __call__(self, *args, **kw):
        return await asyncio.to_thread(self.send, *args, **kw)

    async def do(self, oid, do, **more):
        return await self("POST", "/order", {"id": oid, "do": do, "who": ADMIN, **more})


def web(tmp_path, story, **cfg):
    async def go(w):
        call = Client(w)
        w.bot.webapi = call.web
        try:
            await story(w, call)
        finally:
            await asyncio.to_thread(call.web.stop)

    run(tmp_path, go, **{**CFG, **cfg})


def test_only_signed_requests_get_in(tmp_path):
    async def story(w, call):
        assert (await call("GET", "/overview"))[0] == 200
        assert (await call("GET", "/overview", key="x" * 40))[0] == 401
        assert (await call("GET", "/overview", at=time.time() - 120))[0] == 401
        assert (await call("GET", "/overview", nonce="a" * 20))[0] == 200
        assert (await call("GET", "/overview", nonce="a" * 20))[0] == 401  # gửi lại y nguyên
        assert (await call("GET", "/overview", nonce="ngắn".encode().hex()[:4]))[0] == 401
        assert (await call("GET", "/khong-co"))[0] == 404
        for bad in ("/order?id=x", "/order?id=%C2%B2", "/order?id=" + "9" * 40, "/orders?page=-1"):
            assert (await call("GET", bad))[0] == 400, bad
        assert (await call("GET", "/order?id=77"))[0] == 410
        assert (await call("POST", "/order", [1]))[0] == 400
        assert w.bot.errors == 0

    web(tmp_path, story)


def test_whole_order_from_the_web(tmp_path):
    async def story(w, call):
        await w.say(KH, GROUP + " gấp <nhé>")
        look = (await call("GET", "/overview"))[1]
        assert [o["id"] for o in look["attention"]["waiting"]] == [1001] and look["now"]["links"] == 1 and look["series"][-1]["links"] == 1
        order = (await call("GET", "/order?id=1001"))[1]
        assert order["can"] == ["reply", "quote", "deny"] and order["talk"][-1]["text"] == "gấp <nhé>"
        assert order["suggest"][0]["key"] == "group" and order["customer"]["id"] == KH

        assert order["reference"] == [{"name": "Group", "price": "từ 5.000.000đ, 2-14 ngày làm việc"}]
        w.tg.calls.clear()
        assert (await call.do(1001, "reply", text="3 triệu nhé"))[0] == 200
        await w.bot.flush()
        assert "3 triệu nhé" in w.seen(KH)
        assert (await call.do(1001, "reply", text=" "))[0] == 400
        assert not (await call("GET", "/overview"))[1]["attention"]["waiting"]

        code, out = await call.do(1001, "quote", v=0, text="20k")
        assert code == 400 and out["low"] == 20_000 and w.store.order(1001).amount == 0  # giá thấp bất thường phải bấm lần nữa
        assert (await call.do(1001, "quote", v=0, text="mắc"))[0] == 400
        w.tg.calls.clear()
        code, out = await call.do(1001, "quote", v=0, text="2tr5, 5 ngày, BH 7 ngày")
        assert not out["reference"]
        assert code == 200 and out["state"] == "wait" and out["amount"] == 2_500_000 and out["can"] == ["reply", "quote", "deny", "got"]
        await w.bot.flush()
        await asyncio.sleep(0.2)
        assert "giá 2.500.000đ" in w.seen(KH)
        assert "Đã có giá, chờ khách" in w.seen(ADMIN)  # thẻ trong Telegram cũng đổi theo
        code, out = await call.do(1001, "quote", v=0, text="9tr")  # tab cũ
        assert code == 409 and out["order"]["amount"] == 2_500_000

        assert (await call.do(1001, "done"))[0] == 409  # chưa trả tiền
        assert (await call.do(1001, "got", amount=1))[0] == 409
        assert (await call.do(1001, "got", amount=2_500_000))[1]["state"] == "doing"
        assert (await call.do(1001, "got", amount=2_500_000))[0] == 409
        code, out = await call.do(1001, "done")
        assert out["state"] == "done" and out["until"] and out["payments"][0]["how"] == "Admin xác nhận tay"
        assert "chốt giá 2.500.000đ" in [r["what"] for r in out["log"]]
        assert (await call.do(1001, "xoa"))[0] == 400
        assert (await call("GET", "/orders?tab=done&q=%231001"))[1]["count"] == 1
        assert (await call("GET", "/orders?tab=talk"))[1]["count"] == 0
        assert (await call("GET", "/orders?q=%25"))[1]["count"] == 0  # dấu % không phải là 'tất cả'

    web(tmp_path, story)


def test_same_buttons_as_the_bot(tmp_path):
    """Ở mọi trạng thái, web chỉ đưa ra việc mà bot cũng cho làm, và việc đưa ra thì làm được."""
    from test_flow import one_of_each

    async def story(w, call):
        ids = await one_of_each(w)
        want = {
            "quote": ["reply", "quote", "deny"],
            "wait": ["reply", "quote", "deny", "got"],
            "part": ["reply", "got"],
            "claimed": ["reply", "got", "unseen"],
            "check": ["reply", "ok", "no"],
            "doing": ["reply", "done", "no"],
            "done": ["reply", "redo"],
            "refund": ["reply", "back"],
            "refunded": ["reply"],
            "cancel": ["reply"],
        }
        for name, can in want.items():
            assert (await call("GET", f"/order?id={ids[name]}"))[1]["can"] == can, name
        assert (await call.do(ids["claimed"], "unseen"))[0] == 200
        assert (await call.do(ids["part"], "got", amount=4_000_000))[1]["state"] == "doing"
        assert (await call.do(ids["check"], "ok"))[1]["state"] == "doing" and (await call.do(ids["check"], "ok"))[0] == 409
        assert (await call.do(ids["doing"], "no"))[1]["owed"] == 5_000_000
        assert (await call.do(ids["refund"], "back"))[1]["state"] == "refunded"
        assert (await call.do(ids["done"], "redo"))[1]["state"] == "doing"
        assert (await call.do(ids["quote"], "deny", v=0))[1]["state"] == "cancel"
        tabs = (await call("GET", "/orders"))[1]["tabs"]
        assert sum(tabs[k] for k in ("talk", "check", "doing", "refund", "done", "closed")) == len(ids)

    web(tmp_path, story)


def test_star_refund_waits_for_telegram(tmp_path):
    async def story(w, call):
        await w.deal(KH, GROUP)
        await w.pay_stars(KH, "mr:1001:5000000", 14800)
        await call.do(1001, "no")
        w.tg.no_refund = "INTERNAL"
        code, out = await call.do(1001, "back")
        assert code == 502 and out["stars"] and w.store.order(1001).state == "refund"
        w.tg.no_refund = ""
        assert (await call.do(1001, "back"))[1]["state"] == "refunded" and not w.store.stars_of(1001)

    web(tmp_path, story, stars_rate=338)


def test_login_link_works_once(tmp_path):
    async def story(w, call):
        for cmd in ("/login", "/web"):  # khách không lấy được, kể cả bằng tên lệnh cũ
            assert not re.search("example.org", await w.say(KH, cmd))
        assert re.search("example.org", await w.say(ADMIN, "/web"))  # tên cũ vẫn dùng được
        await w.tap(KH, "A:web")
        assert "example.org" not in w.seen(KH)

        async def link():
            return re.search(r"https://example\.org/([\w-]{32})/", await w.say(ADMIN, "/login"))[1]

        first, code = await link(), await link()
        assert not (await call("GET", "/login?code=" + first))[1]["ok"]  # lấy link mới thì link cũ hết tác dụng
        assert (await call("GET", "/login?code=" + code))[1]["ok"] and (await call("GET", "/login?code=" + code))[1][
            "ok"
        ]  # chỉ xem thì chưa mất
        with open(w.store.path, "rb") as f:
            assert code.encode() not in f.read()
        got = await asyncio.gather(*[call("POST", "/login", {"code": code}) for _ in range(5)])
        assert sorted(c for c, _ in got) == [200, 410, 410, 410, 410] and next(d for c, d in got if c == 200)["id"] == ADMIN
        late = await link()
        with w.store.tx() as db:
            db.execute("UPDATE logins SET until=1")
        assert not (await call("GET", "/login?code=" + late))[1]["ok"] and (await call("POST", "/login", {"code": late}))[0] == 410
        assert "A:web" in (await w.say(ADMIN, "/admin"), buttons_in(w, ADMIN))[1]

    web(tmp_path, story)


def test_someone_who_is_no_longer_admin(tmp_path):
    async def story(w, call):
        await w.say(KH, GROUP)
        for path in ("/order", "/customer", "/price", "/assign"):
            code, out = await call("POST", path, {"id": 1001, "do": "deny", "v": 0, "who": KH})
            assert code == 403 and out["gone"]
        assert (await call("GET", f"/order?id=1001&who={KH}"))[0] == 403 and (await call("GET", f"/order?id=1001&who={ADMIN}"))[0] == 200
        assert w.store.order(1001).state == "quote"
        assert (await call("POST", "/login", {"code": w.store.login_new(KH, 300)}))[0] == 410

    web(tmp_path, story)


def test_customers_prices_and_unknown_money(tmp_path):
    async def story(w, call):
        await w.deal(KH, GROUP)
        people = (await call("GET", f"/customers?q={KH}"))[1]
        assert people["count"] == 1 and people["customers"][0]["orders"] == 1 and people["customers"][0]["open"] == 1
        assert (await call("POST", "/customer", {"id": KH2, "do": "block", "who": ADMIN}))[0] == 200 and w.store.is_blocked(KH2)
        assert (await call("POST", "/customer", {"id": ADMIN, "do": "block", "who": ADMIN}))[0] == 400
        assert (await call("POST", "/customer", {"id": 999, "do": "block", "who": ADMIN}))[0] == 410
        assert (await call("POST", "/customer", {"id": KH2, "do": "say", "text": "x", "who": ADMIN}))[0] == 409
        w.tg.calls.clear()
        assert (await call("POST", "/customer", {"id": KH, "do": "say", "text": "chào bạn", "who": ADMIN}))[0] == 200
        await w.bot.flush()
        assert "chào bạn" in w.seen(KH)

        out = (await call("POST", "/price", {"platform": "youtube", "key": "vid", "text": "1tr5, 1-3 ngày, BH 7", "who": ADMIN}))[1]
        assert w.store.prices()["youtube", "vid"] == (1_500_000, "1-3 ngày", 7) and "YouTube" in str(out)
        assert (await call("POST", "/price", {"platform": "youtube", "key": "zzz", "text": "1tr", "who": ADMIN}))[0] == 400
        assert (await call("POST", "/price", {"platform": "youtube", "key": "vid", "text": "", "who": ADMIN}))[0] == 200
        assert ("youtube", "vid") not in w.store.prices()

        w.store.money_in("hub:z", None, 5_000_000, "chuyen tien")
        money = (await call("GET", "/overview"))[1]["attention"]["unknown"][0]
        assert money["amount"] == 5_000_000
        assert (await call("POST", "/assign", {"row": money["row"], "order": 999, "who": ADMIN}))[0] == 409
        assert (await call("POST", "/assign", {"row": money["row"], "order": 1001, "who": ADMIN}))[0] == 200
        assert w.store.order(1001).state == "doing" and not (await call("GET", "/overview"))[1]["attention"]["unknown"]
        log = (await call("GET", "/log"))[1]
        assert log["count"] >= 5 and any(r["what"].startswith("chặn khách") for r in log["log"])

    web(tmp_path, story)


def test_big_body_is_refused(tmp_path):
    async def story(w, call):
        assert (await call("POST", "/order", {"id": 1, "text": "a" * 40_000}))[0] == 413

    web(tmp_path, story)


@pytest.mark.skipif(sys.platform == "win32", reason="Python trên Windows không có socket dạng tệp")
def test_socket_file(tmp_path):
    async def story(w, call):
        assert (await call("GET", "/overview"))[0] == 200

    (tmp_path / "s").mkdir()
    web(tmp_path, story, web_listen=f"unix:{tmp_path}/s/web.sock")


@pytest.mark.parametrize(
    "bad",
    [{"web_secret": "ngan"}, {"web_listen": "0.0.0.0:8121"}, {"web_listen": "unix:"}, {"web_listen": "x"}, {"web_url": "http://a.vn"}],
)
def test_unsafe_settings_are_refused(bad):
    good = {"token": "1:x", "admins": (1,), "account_no": "1", **CFG, "web_listen": "127.0.0.1:8121"}
    Settings(**good).validate()
    with pytest.raises(ValueError):
        Settings(**{**good, **bad}).validate()


def test_overview_agrees_with_the_bot(tmp_path):
    """Số trên web khớp với /stats của bot, cột biểu đồ cộng lại đúng bằng tổng, kỳ trước tính riêng."""
    from test_flow import one_of_each

    async def story(w, call):
        await one_of_each(w)
        want = w.store.report(0)
        for name in ("today", "7", "30", "90", "365", "month", "all"):
            out = (await call("GET", "/overview?period=" + name))[1]
            assert out["period"] == name and {k: out["now"][k] for k in out["now"]} == {k: want[k] for k in out["now"]}, name
            assert all(sum(d[k] for d in out["series"]) == want[k] for k in ("links", "closed", "done", "money")), name
            assert not any(out["before"].values())
            assert (
                len(out["series"])
                == {"today": 24, "7": 7, "30": 30, "90": 13, "365": 12, "month": time.gmtime(time.time() + 7 * 3600).tm_mday, "all": 1}[
                    name
                ]
            )
        assert out["stages"]["wait"]["n"] == 3 and out["stages"]["wait"]["claimed"] == 1 and out["stages"]["refund"]["money"] == 5_000_000
        with w.store.tx() as db:  # chuyển hết về 8 ngày trước
            for table, col in (("orders", "created"), ("events", "at"), ("payments", "at"), ("returns", "at")):
                db.execute(f"UPDATE {table} SET {col}={col}-8*86400")
        out = (await call("GET", "/overview?period=7"))[1]
        assert not any(out["now"].values()) and out["before"]["links"] == want["links"] and out["before"]["money"] == want["money"]

    web(tmp_path, story)


def test_chart_edges():
    from calendar import timegm

    from mrbot.web import span

    now = timegm((2027, 1, 31, 18, 30, 0))  # 01:30 ngày 01/02 giờ Việt Nam
    for name in ("today", "7", "30", "90", "365"):
        edges, _ = span(name, now)
        assert edges == sorted(edges) and edges[0] <= now
        if name != "today":
            assert edges[-1] <= now
    edges, back = span("month", now)
    assert len(edges) == 1 and edges[0] == timegm((2027, 1, 31, 17, 0, 0)) and back == 31 * 86400  # mùng 1/2, so với tháng 1
    assert len(span("all", now, timegm((2026, 11, 30, 18, 0, 0)))[0]) == 3 and len(span("all", now)[0]) == 1
    months = [time.strftime("%d/%m/%Y %H", time.gmtime(e + 7 * 3600)) for e in span("365", now)[0]]
    assert months[0] == "01/03/2026 00" and months[-1] == "01/02/2027 00"
