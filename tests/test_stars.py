"""Trả tiền bằng Telegram Stars."""

import pytest
from test_flow import ADMIN, GROUP, KH, KH2, run

from mrbot.stars import read_payload, star_price

PAY = "mr:1001:5000000"
CFG = dict(stars_rate=338, usdt_address="Txyz", usdt_rate=26000)


def calls(w, name):
    return [d for n, d in w.tg.calls if n == name]


def test_choose_stars_and_pay(tmp_path):
    async def story(w):
        out = await w.deal(KH, GROUP)
        assert "giá chốt 5.000.000đ" in out and "⭐ 14.800 sao" in out and "m:1001:bank" in out and "m:1001:usdt" in out
        assert "Số tài khoản" not in out
        assert "Số tài khoản" in await w.tap(KH, "m:1001:bank") and "o:1001" in w.seen(KH)
        await w.tap(KH, "m:1001:stars")
        (bill,) = calls(w, "sendInvoice")
        assert bill["payload"] == PAY and "14800" in str(bill["prices"]) and "pay" in str(bill["reply_markup"])
        assert "ALERT" in await w.tap(KH2, "m:1001:stars")
        assert not await w.pay_stars(KH2, PAY, 14800)  # người khác trả bằng hoá đơn chuyển tiếp
        assert not await w.pay_stars(KH, PAY, 10)
        assert not await w.pay_stars(KH, "la", 14800)
        assert await w.pay_stars(KH, PAY, 14800)
        assert "Đã nhận đủ tiền" in w.seen(KH) and "Khách đã trả đủ 5.000.000đ" in w.seen(ADMIN) and "14.800 sao" in w.seen(ADMIN)
        await w.stars_taken(KH, PAY, 14800)  # Telegram báo lại lần nữa
        assert w.store.order(1001).paid == 5_000_000 and not calls(w, "refundStarPayment") and w.seen(ADMIN) == ""
        assert not await w.pay_stars(KH, PAY, 14800, "c2")

    run(tmp_path, story, **CFG)


def test_stars_come_back_when_bank_money_arrived_first(tmp_path):
    async def story(w):
        await w.deal(KH, GROUP)
        w.store.money_in("bank", 1001, 5_000_000)
        w.tg.no_refund = "INTERNAL"
        out = await w.stars_taken(KH, PAY, 14800)
        assert "trả lại 14.800 sao" in out and w.store.order(1001).paid == 5_000_000
        assert len(w.store.stars_to_return()) == 1  # lần đầu Telegram lỗi thì còn trong hàng chờ
        w.tg.no_refund = ""
        await w.bot.return_unneeded_stars()
        assert calls(w, "refundStarPayment")[0]["telegram_payment_charge_id"] == "c1" and not w.store.stars_to_return()

    run(tmp_path, story, **CFG)


def test_refund_in_stars(tmp_path):
    async def story(w):
        await w.deal(KH, GROUP)
        await w.pay_stars(KH, PAY, 14800)
        await w.tap(ADMIN, "A:no:1001")
        out = w.seen(KH)
        assert "trả thẳng về tài khoản Telegram" in out and "số tài khoản" not in out
        assert "trả thẳng về tài khoản" in await w.tap(KH, "o:1001")
        await w.say(KH, "cảm ơn nhiều nhé")  # không bị hiểu nhầm là nơi nhận tiền
        assert w.store.order(1001).refund_to == "Telegram Stars"
        assert "Hoàn 14.800 sao" in await w.tap(ADMIN, "A:v:1001")
        assert "14.800 sao" in await w.tap(ADMIN, "A:ask:back:1001") and not calls(w, "refundStarPayment")
        w.tg.no_refund = "INTERNAL"
        assert "chưa trả được sao" in await w.tap(ADMIN, "A:back:1001") and w.store.order(1001).state == "refund"
        w.tg.no_refund = "CHARGE_ALREADY_REFUNDED"  # lần trước thật ra đã trả
        await w.tap(ADMIN, "A:back:1001")
        assert "Đã hoàn 5.000.000đ" in w.seen(KH) and w.store.order(1001).state == "refunded"
        w.tg.no_refund = ""
        assert "ALERT" in await w.tap(ADMIN, "A:back:1001") and not calls(w, "refundStarPayment")

    run(tmp_path, story, **CFG)


def test_bank_and_stars_together(tmp_path):
    async def story(w):
        await w.deal(KH, GROUP)
        w.store.money_in("bank", 1001, 1_000_000)
        assert not await w.pay_stars(KH, PAY, 14800)  # hoá đơn cũ, giờ chỉ còn thiếu 4 triệu
        assert await w.pay_stars(KH, "mr:1001:4000000", star_price(4_000_000, 338))
        await w.tap(ADMIN, "A:no:1001")
        assert "nhắn thẳng admin" in w.seen(KH)
        out = await w.tap(ADMIN, "A:ask:back:1001")
        assert "11.840 sao" in out and "1.000.000đ" in out and "tự chuyển" in out

    run(tmp_path, story, **CFG)


def test_price_changed_after_the_invoice(tmp_path):
    async def story(w):
        await w.deal(KH, GROUP)
        await w.tap(KH, "m:1001:stars")
        assert w.store.quote(1001, 1, 6_000_000, "", 0, ADMIN)
        assert not await w.pay_stars(KH, PAY, 14800)
        await w.stars_taken(KH, PAY, 14800)  # sao bị trừ đúng lúc giá vừa tăng: trả lại, không tính là đã trả
        assert calls(w, "refundStarPayment") and w.store.order(1001).paid == 0
        w.store.claim(1001, KH, "bank")
        assert not await w.pay_stars(KH, "mr:1001:6000000", star_price(6_000_000, 338))  # đang kiểm tra tiền chuyển khoản

    run(tmp_path, story, **CFG)


def test_telegram_refuses_the_invoice(tmp_path):
    async def story(w):
        await w.deal(KH, GROUP)
        w.tg.no_invoice = True
        out = await w.tap(KH, "m:1001:stars")
        assert "không nhận hoá đơn 14.800 sao" in out and "m:1001:bank" in out and "m:1001:stars" not in out

    run(tmp_path, story, **CFG)


def test_blocked_customer_who_already_paid(tmp_path):
    async def story(w):
        await w.deal(KH, GROUP)
        w.store.block(KH, True)
        await w.stars_taken(KH, PAY, 14800)
        assert w.store.order(1001).state == "doing"

    run(tmp_path, story, **CFG)


def test_no_stars_are_taken_in_test_mode(tmp_path):
    async def story(w):
        await w.deal(ADMIN, GROUP)
        assert "T:1001:5000000" in w.seen(ADMIN)
        await w.tap(ADMIN, "m:1001:stars")
        assert calls(w, "sendInvoice")
        assert not await w.pay_stars(ADMIN, PAY, 14800)
        assert w.store.order(1001).state == "wait"

    run(tmp_path, story, test=True, **CFG)


def test_only_stars(tmp_path):
    async def story(w):
        out = await w.deal(KH, GROUP)
        assert "m:1001:stars" in out and "m:1001:bank" not in out

    run(tmp_path, story, stars_rate=338, account_no="")


@pytest.mark.parametrize("amount,stars", [(50_000, 150), (5_500_000, 16_280), (5_000_000, 14_800), (3380, 10), (1, 10), (3381, 20)])
def test_star_price(amount, stars):
    assert star_price(amount, 338) == stars


@pytest.mark.parametrize("text,want", [(PAY, (1001, 5_000_000)), ("", None), ("mr:1", None), ("mr:1:-5", None), ("stars:1:2", None)])
def test_payload(text, want):
    assert read_payload(text) == want
