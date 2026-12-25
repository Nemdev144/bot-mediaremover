"""Đường đi của khách từ /start tới khi xong đơn, và các tình huống phụ."""

import json
import time

import pytest
from test_flow import ADMIN, GROUP, KH, KH2, buttons_in, run

from mrbot.catalog import PLATFORMS
from mrbot.texts import due

NEW = 55


def all_prices(w):
    w.store.set_prices({(p, k): (1_000_000, "1-7 ngày", 7) for p, (_, types) in PLATFORMS.items() for k, *_ in types})
    w.store.set_prices({("facebook", "group"): (5_000_000, "2-14 ngày", 30)})


def sent(w, uid):
    return [
        name for name, d in w.tg.calls if int(d.get("chat_id", 0) or 0) == uid and name in ("sendMessage", "sendPhoto", "editMessageText")
    ]


def test_whole_journey(tmp_path):
    async def story(w):
        all_prices(w)
        out = await w.say(NEW, "/start")
        assert sent(w, NEW) == ["sendMessage"] and "Chào <b>U&lt;55&gt;" in out  # một tin, không hỏi ngôn ngữ
        assert [b for b in buttons_in(w, NEW) if b.startswith("p:")] == ["p:facebook", "p:tiktok", "p:instagram", "p:youtube", "p:maps"]
        assert "11 nền tảng khác" in out and "l:en" in out
        assert len([b for b in buttons_in_after(w, NEW, await w.tap(NEW, "all")) if b.startswith("p:")]) == 16
        assert "5.000.000đ" in await w.tap(NEW, "p:facebook")
        out = await w.say(NEW, GROUP)
        assert "Đúng rồi, thanh toán" in out and "Số tài khoản" not in out and "sendPhoto" not in sent(w, NEW)
        out = await w.tap(NEW, "m:1001:")
        assert "Số tài khoản" in out and "Bảo hành" not in out and "sendPhoto" in sent(w, NEW)
        assert "không cần chờ" in await w.tap(NEW, "c:1001:bank:5000000")
        assert "bot nhắn bạn ngay" in await w.tap(NEW, "o:1001")
        await w.tap(ADMIN, "A:got:1001:5000000")
        await w.tap(ADMIN, "A:take:1001")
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


def buttons_in_after(w, uid, _):
    return buttons_in(w, uid)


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
        for i in range(4):
            await w.say(KH, f"{GROUP}{i}")
        w.store.money_in("t", 1001, 5_000_000)
        out = await w.say(KH, "/start")
        assert "<b>4</b> đơn đang mở" in out
        assert [b for b in buttons_in(w, KH) if b[:2] in ("o:", "m:")] == ["o:1001", "m:1004:", "m:1003:"] or "o:1001" in out
        assert "Số tài khoản" in await w.tap(KH, "m:1004:")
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
        for i in range(15):
            await w.tap(KH2, "f")
            assert "Đã gửi" in await w.say(KH2, f"câu {i}")
        await w.tap(KH2, "f")
        assert "chờ một chút" in await w.say(KH2, "nữa")

    run(tmp_path, story)


@pytest.mark.parametrize("platform", list(PLATFORMS))
def test_how_to_get_the_link(tmp_path, platform):
    async def story(w):
        all_prices(w)
        for lang in ("vi", "en"):
            await w.tap(KH, "l:" + lang)
            await w.tap(KH, "p:" + platform)
            assert "how:" + platform in buttons_in(w, KH)
            assert "3. " in await w.tap(KH, "how:" + platform) and "p:" + platform in buttons_in(w, KH)

    run(tmp_path, story)


def test_two_links_choose_one_then_the_other(tmp_path):
    async def story(w):
        out = await w.say(KH, f"{GROUP}1\n{GROUP}2 {'https://www.facebook.com/groups/' + 'x' * 90}")
        assert "Bot thấy 3 link" in out
        for i, oid in ((1, 1001), (0, 1002)):
            await w.tap(KH, f"u:{i}")
            assert sent(w, KH) == ["sendMessage"]  # danh sách link vẫn còn ở trên để bấm tiếp
            assert w.store.order(oid).link.endswith(str(i + 1))
        for bad in ("u:9", "u:x", "u"):
            assert "ALERT" in await w.tap(KH, bad)
        assert "ALERT" in await w.tap(KH2, "u:0")

    run(tmp_path, story)


def test_use_another_link(tmp_path):
    async def story(w):
        await w.say(KH, GROUP)
        assert "ALERT" in await w.tap(KH2, "n:1001")
        assert "Dán link khác" in await w.tap(KH, "n:1001") and w.store.order(1001).state == "cancel"
        assert "ALERT" in await w.tap(KH, "n:1001")
        await w.say(KH, GROUP + "5")
        w.store.money_in("t", 1002, 1_000_000)
        assert "ALERT" in await w.tap(KH, "n:1002")  # đã trả một phần thì không bỏ ngang được

    run(tmp_path, story)


def test_failed_order_explains_the_refund(tmp_path):
    async def story(w):
        await w.say(KH, GROUP)
        w.store.money_in("t", 1001, 5_000_000)
        await w.tap(ADMIN, "A:no:1001")
        assert "không gỡ được link này" in w.seen(KH) and "5.000.000đ" in w.seen(KH)
        assert "nơi nhận tiền" in await w.tap(KH, "o:1001")
        await w.say(KH, "VCB 0123 Nguyen A")
        assert "Nhắn vào đây nơi nhận" not in await w.tap(KH, "o:1001")

    run(tmp_path, story)


def test_late_order_says_so(tmp_path):
    async def story(w):
        await w.say(KH, GROUP)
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


def test_buttons_of_the_previous_version_still_work(tmp_path):
    """Tin nhắn cũ trong khung chat của khách vẫn còn nút cũ."""

    async def story(w):
        await w.say(KH, GROUP)
        for data in ("m:1001:bank", "o:1001", "po", "h", "ol:0", "t:facebook:me", "l:vi", "d:1001"):
            out = await w.tap(KH, data)
            assert out and "ALERT" not in out, data
        assert json.loads("[]") == w.store.notices()

    run(tmp_path, story)
