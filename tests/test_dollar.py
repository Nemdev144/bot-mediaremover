"""Giá đô cho khách tiếng Anh, và việc làm ở bot được web thấy đủ."""

import pytest
from test_flow import ADMIN, GROUP, KH, KH2, buttons_in, run
from test_web import web

from mrbot.catalog import dollars, parse_money, usd
from mrbot.deal import parse_quote

RATE = {"usdt_address": "Txyz", "usdt_rate": 26000, "stars_rate": 338, "support": "@hotro"}


@pytest.mark.parametrize(
    "text,want",
    [
        ("200$", 5_200_000),
        ("$200", 5_200_000),
        ("200 usd", 5_200_000),
        ("200USDT", 5_200_000),
        ("$1,200", 31_200_000),
        ("$1,200.50", 31_213_000),
        ("199.99$", 5_199_740),
        ("5tr2", 5_200_000),
        ("0.1$", None),  # dưới 10.000đ
        ("1,20$", None),
        ("1.200$", None),  # không đoán là 1200 hay 1,2
        ("-5$", None),
        ("$", None),
    ],
)
def test_typed_dollars(text, want):
    assert parse_money(text, 26000) == want
    if "$" in text or "us" in text.lower():
        assert parse_money(text) is None  # chưa đặt tỷ giá thì không nhận giá đô


def test_dollars_come_back_exactly():
    for rate in (26000, 26050, 25999, 27123):
        for cents in (100, 485, 9999, 20000, 19231, 123456):
            vnd = parse_money(f"${cents / 100:.2f}", rate)
            assert dollars(vnd, rate) * 100 == cents, (rate, cents)
    assert usd(5_200_000, 26000) == "$200" and usd(5_000_000, 26000) == "$192.31" and usd(31_200_000, 26000) == "$1,200"


@pytest.mark.parametrize(
    "text",
    [
        "200$, 3-10 ngày, BH 30 ngày",
        "200$ 3-10 ngày, BH 30 ngày",
        "$200 3-10 ngày; BH 30 ngày",
        "$200, 3-10 ngày, BH 30 ngày",
        "$200,3-10 ngày, BH 30 ngày",
    ],
)
def test_quote_in_dollars(text):
    assert parse_quote(text, rate=26000) == (5_200_000, "3-10 ngày", 30)


def test_english_customer_pays_in_dollars(tmp_path):
    async def story(w):
        await w.tap(KH, "l:en")
        await w.say(KH, GROUP)
        out = await w.tap(ADMIN, "A:price:1001:0")
        assert "200$" in out and "xem giá bằng USD" in out
        w.tg.calls.clear()
        out = await w.say(ADMIN, "200$, 3-10 ngày")
        assert "5.200.000đ" in out and "Khách thấy giá <b>$200</b>" in out
        await w.bot.flush()
        assert "Order #1001: $200" in w.seen(KH) and "VND" not in w.seen(KH) and "đ" not in w.seen(KH)
        assert "$200 (5.200.000đ)" in await w.say(ADMIN, "1001")
        await w.tap(KH, "o:1001")
        assert [b.split(":")[2] for b in buttons_in(w, KH) if b.startswith("m:")] == ["usdt", "stars", "bank"]  # chuyển khoản để cuối
        assert "$200" in await w.tap(KH, "m:1001:bank") and "Amount: <b>5,200,000 VND" in w.seen(KH)
        assert "200.00" in await w.tap(KH, "m:1001:usdt")
        w.store.money_in("t", 1001, 5_200_000)
        w.store.refuse(1001, ADMIN)
        await w.bot.flush()
        assert "full refund of <b>$200</b>" in w.seen(KH)
        assert "Cần hoàn: <b>$200 (5.200.000đ)</b>" in await w.say(ADMIN, "1001")

    run(tmp_path, story, **RATE)


def test_vietnamese_customer_sees_no_dollar(tmp_path):
    async def story(w):
        await w.say(KH, GROUP)
        assert "xem giá bằng USD" not in await w.tap(ADMIN, "A:price:1001:0")
        await w.say(ADMIN, "200$, 3-10 ngày")
        out = await w.tap(KH, "o:1001")
        assert "giá 5.200.000đ" in out and "$" not in out
        assert [b.split(":")[2] for b in buttons_in(w, KH) if b.startswith("m:")][0] == "bank"
        assert "$" not in await w.say(ADMIN, "1001")

    run(tmp_path, story, **RATE)


def test_dollar_price_survives_a_new_rate(tmp_path):
    async def story(w):
        await w.tap(KH, "l:en")
        await w.deal(KH, GROUP, amount=5_200_000)
        object.__setattr__(w.bot.cfg, "usdt_rate", 27000)
        assert "$200" in await w.tap(KH, "o:1001")
        assert "200.00" in await w.tap(KH, "m:1001:usdt")

    run(tmp_path, story, **RATE)


def test_web_sees_what_the_bot_did(tmp_path):
    async def story(w, call):
        await w.tap(KH2, "l:vi")
        await w.say(ADMIN, f"/admin_block {KH2}")
        await w.say(ADMIN, f"/admin_unblock {KH2}")
        await w.tap(ADMIN, "A:pt:facebook:group")
        await w.say(ADMIN, "200$, 5 ngày")
        await w.say(ADMIN, "/admin_broadcast xin chào")
        await w.tap(ADMIN, "A:cast:yes")
        what = [r["what"] for r in (await call("GET", "/log"))[1]["log"]]
        for want in (f"chặn khách {KH2}", f"bỏ chặn khách {KH2}", "giá gợi ý Facebook · Group: 5.200.000đ", "gửi thông báo cho"):
            assert any(x.startswith(want) for x in what), (want, what)
        await w.tap(KH, "l:en")
        await w.say(KH, GROUP)
        assert (await call.do(1001, "quote", v=0, text="$150, 3 ngày"))[1]["amount"] == 3_900_000
        order = (await call("GET", "/order?id=1001"))[1]
        assert order["rate"] == 26000
        tabs, home = (await call("GET", "/orders"))[1]["tabs"], await w.say(ADMIN, "/admin")
        for name, tab in (("Chờ chốt", "talk"), ("Chờ xác nhận tiền", "check"), ("Đang làm", "doing"), ("Cần hoàn tiền", "refund")):
            assert f"{name}: <b>{tabs[tab]}</b>" in home  # hai bên cùng một số

    web(tmp_path, story, **RATE)
