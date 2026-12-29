"""Trả bằng PayPal: nút, trang trả tiền, tiền vào, hoàn tiền, và lúc PayPal hỏng."""

import json

import httpx
import pytest
from test_flow import ADMIN, GROUP, KH, SECRET, run

from mrbot.config import Settings
from mrbot.payments import handle, order_from_code, signed_ok
from mrbot.paypal import good_page

ON = dict(hub_secret=SECRET, hub_url="http://127.0.0.1:8122", paypal="live", support="@hotro")
PAGE = "https://www.paypal.com/checkoutnow?token=ORDER1"


def service(w, code=200, during=None, **change):
    """Dịch vụ trả tiền giả; giữ lại các lần được gọi."""
    asked = []

    def answer(request):
        body = json.loads(request.content)
        good = signed_ok(SECRET, request.headers["X-Hub-Timestamp"], request.headers["X-Hub-Signature"], request.content)
        assert good and request.headers["X-Hub-Bot"] == "mediaremover" and str(request.url) == "http://127.0.0.1:8122/paypal/checkouts"
        asked.append(body)
        if during:
            during()
        return httpx.Response(
            code, json={"checkout_url": PAGE, "amount_vnd": body["amount_vnd"], "amount_usd": "192.31", "mode": "live", **change}
        )

    w.bot.web = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    return asked


def paid(w, amount=5_000_000, tx="paypal:CAP1", oid=1001):
    from mrbot.payments import pay_code

    code = pay_code(oid)
    body = dict(transaction_id=tx, amount=amount, currency="VND", code=code[5:], content=code, provider="paypal", amount_paid="192.31 USD")
    return handle(w.cfg, w.store, json.dumps(body).encode())


def test_pay_with_paypal(tmp_path):
    async def story(w):
        asked = service(w)
        await w.deal(KH, GROUP)
        assert "m:1001:paypal" in await w.tap(KH, "o:1001")
        out = await w.tap(KH, "m:1001:paypal")
        assert "192.31 USD" in out and any(PAGE in str(d.get("reply_markup")) for _, d in w.tg.calls)
        assert order_from_code(asked[0]["code"]) == 1001 and asked[0]["amount_vnd"] == 5_000_000
        assert asked[0]["return_url"] == "https://t.me/b"
        assert paid(w) == (200, "paid") and paid(w) == (200, "duplicate")
        w.tg.calls.clear()
        await w.bot.flush()
        assert "Admin đang xác nhận" in w.seen(KH) and "xác nhận để lên đơn" in w.seen(ADMIN)
        assert w.store.payments_of(1001)[0]["how"] == "PayPal" and "192.31 USD" in w.store.payments_of(1001)[0]["content"]
        assert "m:1001:paypal" not in await w.tap(KH, "o:1001")
        await w.tap(KH, "m:1001:paypal")  # nút cũ trên màn hình trước
        assert len(asked) == 1
        await w.tap(ADMIN, "A:no:1001")
        assert "CAP1" in await w.tap(ADMIN, "A:v:1001") and "192.31 USD" in w.seen(ADMIN)

    run(tmp_path, story, **ON)


@pytest.mark.parametrize(
    "bad",
    [
        dict(code=502, error="paypal_unavailable"),
        dict(checkout_url="https://paypal.com.evil.example/x"),
        dict(amount_vnd=1),
        dict(mode="test"),
    ],
)
def test_paypal_down_offers_other_ways(tmp_path, bad):
    async def story(w):
        service(w, **bad)
        await w.deal(KH, GROUP)
        out = await w.tap(KH, "m:1001:paypal")
        assert "PayPal tạm thời" in out and "m:1001:bank" in out and "m:1001:paypal" not in out
        assert not any("paypal.com" in str(d.get("reply_markup")) for _, d in w.tg.calls)

    run(tmp_path, story, **ON)


def test_only_admin_sees_the_trial(tmp_path):
    async def story(w):
        asked = service(w, mode="test")
        await w.deal(KH, GROUP)
        assert "m:1001:paypal" not in await w.tap(KH, "o:1001")
        await w.tap(KH, "m:1001:paypal")
        assert asked == []
        await w.deal(ADMIN, GROUP)
        assert "m:1002:paypal" in await w.tap(ADMIN, "o:1002")
        assert "chế độ thử" in await w.tap(ADMIN, "m:1002:paypal")

    run(tmp_path, story, **{**ON, "paypal": "admin"})


def test_too_small_and_changed_meanwhile(tmp_path):
    async def story(w):
        await w.deal(KH, GROUP)
        w.store.money_in("t1", 1001, 4_900_000)  # còn 100.000đ, dưới mức nhận PayPal
        assert "m:1001:paypal" not in await w.tap(KH, "o:1001")
        await w.deal(KH, GROUP + "7")
        service(w, during=lambda: w.store.money_in("t2", 1002, 5_000_000))  # tiền ngân hàng vào đúng lúc đang mở trang
        await w.tap(KH, "m:1002:paypal")
        assert not any("paypal.com" in str(d.get("reply_markup")) for _, d in w.tg.calls)

    run(tmp_path, story, **ON)


def test_off_by_default_and_settings(monkeypatch):
    assert Settings().paypal == "off"
    base = dict(token="x", admins=(1,), account_no="1")
    Settings(**base, hub_secret=SECRET, hub_url="https://a.example", paypal="live").validate()
    for bad in (dict(paypal="on"), dict(paypal="live"), dict(paypal="live", hub_secret=SECRET, hub_url="http://a.example")):
        with pytest.raises(ValueError):
            Settings(**base, **bad).validate()
    for name, value in dict(
        BOT_TOKEN="x",
        ADMIN_IDS="1",
        PAYMENT_ACCOUNT_NO="1",
        PAYMENT_HUB_SECRET=SECRET,
        PAYMENT_HUB_URL="http://127.0.0.1:8122/",
        PAYPAL_PAYMENTS="Admin",
        TEST_MODE="",
        WEB_SECRET="",
        USDT_ADDRESS="",
        USDT_RATE="",
    ).items():
        monkeypatch.setenv(name, value)
    got = Settings.from_env()
    assert (got.paypal, got.hub_url, got.paypal_min) == ("admin", "http://127.0.0.1:8122", 126_000)
    monkeypatch.setenv("TEST_MODE", "true")
    assert Settings.from_env().paypal == "off"


def test_only_paypals_own_pages():
    assert good_page(PAGE) and good_page("https://www.sandbox.paypal.com/x")
    for bad in ("http://www.paypal.com/x", "https://notpaypal.com", "https://paypal.com@evil.example", "https://[", "", None):
        assert not good_page(bad)


WALLET = "TPwallet"
USDT = dict(hub_secret=SECRET, hub_url="http://127.0.0.1:8122", usdt_address=WALLET, usdt_rate=26000)


def wallet(w, **change):
    asked = []

    def answer(request):
        body = json.loads(request.content)
        assert signed_ok(SECRET, request.headers["X-Hub-Timestamp"], request.headers["X-Hub-Signature"], request.content)
        assert request.url.path == "/usdt/intents"
        asked.append(body)
        got = {"amount": body["usdt"] + f"{len(asked):02d}", "address": WALLET, "network": "TRC20", "paid": False, **change}
        return httpx.Response(change.get("code", 200), json=got)

    w.bot.web = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    return asked


def test_usdt_from_the_shared_wallet(tmp_path):
    async def story(w):
        asked = wallet(w)
        await w.deal(KH, GROUP)
        out = await w.tap(KH, "m:1001:usdt")
        assert "192.3101" in out and WALLET in out and asked[0]["code"] == "1001-5000000" and asked[0]["usdt"] == "192.31"
        await w.tap(KH, "c:1001:usdt:5000000")
        assert "192.3101 USDT" in w.seen(ADMIN)  # admin thấy đúng số khách được báo
        assert w.store.order(1001).state == "wait"  # admin xác nhận thì mới lên đơn
        await w.tap(ADMIN, "A:ask:got:1001:5000000")
        await w.tap(ADMIN, "A:got:1001:5000000")
        assert w.store.order(1001).state == "doing"
        await w.deal(KH, GROUP + "9")
        w.store.money_in("t", 1002, 2_000_000)  # còn thiếu 3 triệu thì phải có mã và số mới
        await w.tap(KH, "m:1002:usdt")
        assert asked[-1]["code"] == "1002-3000000"

    run(tmp_path, story, **USDT)


@pytest.mark.parametrize(
    "bad",
    [
        dict(address="TOther"),
        dict(network="BEP20"),
        dict(amount="1.00"),
        dict(amount="999"),
        dict(amount="x"),
        dict(amount="NaN"),
        dict(code=503),
    ],
)
def test_usdt_never_shows_a_doubtful_wallet(tmp_path, bad):
    async def story(w):
        wallet(w, **bad)
        await w.deal(KH, GROUP)
        out = await w.tap(KH, "m:1001:usdt")
        assert "USDT tạm thời" in out and "m:1001:bank" in out and "m:1001:usdt" not in out and "TOther" not in out and WALLET not in out

    run(tmp_path, story, **USDT)


def test_usdt_already_in_the_wallet_is_not_asked_twice(tmp_path):
    async def story(w):
        wallet(w, paid=True)
        await w.deal(KH, GROUP)
        out = await w.tap(KH, "m:1001:usdt")
        assert WALLET not in out and w.store.order(1001).claimed == "usdt"
        assert "cần kiểm tra" in w.seen(ADMIN) or "USDT" in w.seen(ADMIN)

    run(tmp_path, story, **USDT)
