"""Đường đi của khách từ /start tới khi xong đơn, và các tình huống phụ."""

import time

import pytest
from test_flow import ADMIN, GROUP, KH, KH2, buttons_in, run

from mrbot.catalog import PLATFORMS
from mrbot.payments import pay_code
from mrbot.texts import due

NEW = 55


def sent(w, uid):
    return [
        name for name, d in w.tg.calls if int(d.get("chat_id", 0) or 0) == uid and name in ("sendMessage", "sendPhoto", "editMessageText")
    ]


def test_whole_journey(tmp_path):
    async def story(w):
        out = await w.say(NEW, "/start")
        assert sent(w, NEW) == ["sendMessage"] and "Chào <b>U&lt;55&gt;" in out  # một tin, không hỏi ngôn ngữ
        assert [b for b in buttons_in(w, NEW) if b.startswith("how:")] == [
            "how:" + p for p in ("facebook", "tiktok", "instagram", "youtube", "maps")
        ]
        assert "11 nền tảng khác" in out and "l:en" in out
        await w.tap(NEW, "all")
        assert len([b for b in buttons_in(w, NEW) if b.startswith("how:")]) == 16
        out = await w.say(NEW, GROUP)
        assert "Đã nhận link" in out and "Số tài khoản" not in out
        await w.tap(ADMIN, "A:price:1001:0")
        await w.say(ADMIN, "5tr, 2-14 ngày, BH 30 ngày")
        assert "Đơn #1001: giá chốt 5.000.000đ" in w.seen(NEW) and "sendPhoto" not in sent(w, NEW)
        out = await w.tap(NEW, "m:1001:bank")
        assert pay_code(1001) in out and "Bảo hành" not in out and "sendPhoto" in sent(w, NEW)
        assert "không cần chờ" in await w.tap(NEW, "c:1001:bank:5000000")
        assert "bot nhắn bạn ngay" in await w.tap(NEW, "o:1001")
        await w.tap(ADMIN, "A:got:1001:5000000")
        assert "Dự kiến xong trước" in w.seen(NEW)
        assert "Dự kiến xong trước" in await w.tap(NEW, "o:1001")
        await w.tap(ADMIN, "A:done:1001")
        out = w.seen(NEW)
        assert "y:1001" in out and "g:1001" in out and "s:1001" not in out
        assert "ALERT" in await w.tap(KH2, "y:1001")
        out = await w.tap(NEW, "y:1001")
        assert "Cảm ơn" in out and "Bảo hành đến" in out and "s:1001:5" in out
        await w.tap(NEW, "y:1001")  # bấm hai lần
        assert len(w.store.events(1001, ("ok",), 9)) == 1
        out = await w.tap(NEW, "o:1001")
        assert "Nội dung hiện lại" in out and "y:1001" not in out and "xác nhận đã gỡ" in out
        assert "Khách đã xác nhận" in await w.tap(ADMIN, "A:v:1001")
        await w.tap(NEW, "s:1001:5")
        assert "s:1001" not in await w.tap(NEW, "y:1001")
        await w.tap(NEW, "g:1001")  # về sau hiện lại
        assert "Khách đã xác nhận" not in await w.tap(ADMIN, "A:v:1001")

    run(tmp_path, story)


@pytest.mark.parametrize("code,word", [("vi", "Chào"), ("en-US", "Hi "), ("fr", "Hi "), (None, "Chào")])
def test_language_follows_telegram(tmp_path, code, word):
    async def story(w):
        plain = w.user
        w.user = lambda uid: {**plain(uid), **({"language_code": code} if code else {})}
        assert word in await w.say(NEW, "/start")
        await w.tap(NEW, "l:vi")
        assert "Chào" in await w.say(NEW, "/start")  # đã tự chọn thì giữ

    run(tmp_path, story)


def test_returning_customer_sees_open_orders(tmp_path):
    async def story(w):
        for i in range(3):
            await w.say(KH, f"{GROUP}{i}")
        w.store.quote(1001, 0, 5_000_000, "", 0, ADMIN)
        out = await w.say(KH, "/start")
        assert "<b>3</b> đơn đang mở" in out
        assert [b for b in buttons_in(w, KH) if b[:2] == "o:"][0] == "o:1001"  # đơn đang cần khách trả lời đứng đầu
        assert "Dán link cần gỡ" in await w.say(KH2, "/start")

    run(tmp_path, story)


def test_words_without_a_link_lead_to_a_person(tmp_path):
    async def story(w):
        out = await w.say(KH, "xoá giúp mình trang giả mạo")
        assert "how" in out and '"f"' in out
        assert "Sao chép liên kết" in await w.tap(KH, "how")
        await w.tap(KH, "f")
        assert "người hỗ trợ sẽ trả lời" in await w.say(KH, "giá <bao nhiêu>? https://a.vn/x")
        assert "giá &lt;bao nhiêu&gt;" in w.seen(ADMIN) and f"A:say:{KH}" in w.seen(ADMIN)
        await w.tap(KH, f"A:say:{KH2}")  # khách không giả làm admin được
        await w.say(KH, "lừa")
        assert w.seen(KH2) == ""
        await w.tap(ADMIN, f"A:say:{KH}")
        assert "Đã gửi" in await w.say(ADMIN, "Bạn gửi link <nhé>")
        assert "MediaRemover trả lời" in w.seen(KH) and "&lt;nhé&gt;" in w.seen(KH) and str(ADMIN) not in w.seen(KH)
        w.store.block(KH, True)
        await w.tap(ADMIN, f"A:say:{KH}")
        assert "không còn trong bot" in await w.say(ADMIN, "x")
        for i in range(40):
            await w.tap(KH2, "f")
            assert "Đã gửi" in await w.say(KH2, f"câu {i}")
        await w.tap(KH2, "f")
        assert "chờ một chút" in await w.say(KH2, "nữa")

    run(tmp_path, story)


@pytest.mark.parametrize("platform", list(PLATFORMS))
def test_how_to_get_the_link(tmp_path, platform):
    async def story(w):
        for lang in ("vi", "en"):
            await w.tap(KH, "l:" + lang)
            await w.tap(KH, "all")
            assert f"how:{platform}:all" in buttons_in(w, KH)
            assert "3. " in await w.tap(KH, f"how:{platform}:all") and buttons_in(w, KH) == ["all"]

    run(tmp_path, story)


def test_failed_order_explains_the_refund(tmp_path):
    async def story(w):
        await w.deal(KH, GROUP)
        w.store.money_in("t", 1001, 5_000_000)
        await w.tap(ADMIN, "A:no:1001")
        assert "không gỡ được link này" in w.seen(KH) and "5.000.000đ" in w.seen(KH)
        assert "t.me/hotro?text=" in w.seen(KH) and "1001" in w.seen(KH).split("?text=")[1]
        assert "nhắn thẳng admin" in await w.tap(KH, "o:1001") and "t.me/hotro?text=" in w.seen(KH)

    run(tmp_path, story, support="@hotro")


def test_late_order_says_so(tmp_path):
    async def story(w):
        await w.deal(KH, GROUP)
        w.store.money_in("t", 1001, 5_000_000)
        with w.store.tx() as db:
            db.execute("UPDATE events SET at=at-20*86400")
        assert "lâu hơn dự kiến" in await w.tap(KH, "o:1001")

    run(tmp_path, story)


FRIDAY = 1798160400  # 25/12/2026 08:00 giờ Việt Nam


@pytest.mark.parametrize(
    "text,day",
    [("2-14 ngày", "08/01"), ("1-72 giờ", "28/12"), ("1 ngày làm việc", "28/12"), ("2 – 14 ngày làm việc", "14/01"), ("1 tuần", "01/01")],
)
def test_expected_day(text, day):
    assert time.strftime("%d/%m", time.gmtime(due(text, FRIDAY) + 7 * 3600)) == day


@pytest.mark.parametrize("text", ["", "nhanh", "sớm nhất", "99999 ngày"])
def test_unreadable_time_shows_nothing(text):
    assert due(text, FRIDAY) is None
