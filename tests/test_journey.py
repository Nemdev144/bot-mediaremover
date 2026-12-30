"""Đường đi của khách từ /start tới khi xong đơn, và các tình huống phụ."""

import time

import pytest
from test_flow import ADMIN, GROUP, KH, KH2, buttons_in, run

from mrbot.payments import pay_code
from mrbot.texts import LANGS, due

NEW = 55


def sent(w, uid):
    return [
        name for name, d in w.tg.calls if int(d.get("chat_id", 0) or 0) == uid and name in ("sendMessage", "sendPhoto", "editMessageText")
    ]


def test_whole_journey(tmp_path):
    async def story(w):
        out = await w.say(NEW, "/start")
        assert buttons_in(w, NEW) == ["l:" + code for code in LANGS] and "Tiếng Việt" in out  # chọn ngôn ngữ trước, đủ như website
        out = await w.tap(NEW, "l:vi")
        assert sent(w, NEW) == ["editMessageText"] and "Chào <b>U&lt;55&gt;" in out
        assert [b for b in buttons_in(w, NEW) if b.startswith("how:")] == [
            "how:" + p for p in ("facebook", "tiktok", "instagram", "youtube", "maps")
        ]
        assert "11 nền tảng khác" in out and "lg" in buttons_in(w, NEW)
        await w.tap(NEW, "all")
        assert len([b for b in buttons_in(w, NEW) if b.startswith("how:")]) == 16
        out = await w.say(NEW, GROUP)
        assert "Đã nhận link" in out and "Số tài khoản" not in out
        await w.tap(ADMIN, "A:price:1001:0")
        await w.say(ADMIN, "5tr, 2-14 ngày, BH 30 ngày")
        assert "Đơn #1001: giá 5.000.000đ" in w.seen(NEW) and "sendPhoto" not in sent(w, NEW)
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


@pytest.mark.parametrize(
    "code,word", [("vi", "chưa có đơn"), ("en-US", "no orders yet"), ("fr", "pas encore de commande"), (None, "chưa có đơn")]
)
def test_language_follows_telegram(tmp_path, code, word):
    async def story(w):
        plain = w.user
        w.user = lambda uid: {**plain(uid), **({"language_code": code} if code else {})}
        assert word in await w.say(NEW, "/don")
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


def test_words_without_a_link_lead_to_the_admin(tmp_path):
    async def story(w):
        out = await w.say(KH, "xoá giúp mình trang giả mạo")
        assert "how" in out and "t.me/hotro" in out and w.seen(ADMIN) == ""
        assert "Sao chép liên kết" in await w.tap(KH, "how")

    run(tmp_path, story, support="@hotro")


def test_no_contact_button_without_an_account(tmp_path):
    async def story(w):
        for text in ("xin chào", GROUP, "/support"):
            assert "t.me/" not in await w.say(KH, text)
        await w.tap(KH, "o:1001")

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
        w.store.approve(1001, ADMIN)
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


def test_customer_comes_from_the_website(tmp_path):
    async def story(w):
        out = await w.say(77, "/start facebook_en")
        assert "Paste the Facebook link" in out and "Copy link" in out and "lg" in buttons_in(w, 77)
        assert "Hi <b>" in await w.say(78, "/start web_en")  # trang chủ web: màn hình đầu như thường
        assert "Paste the Facebook link" in await w.say(77, "/start facebook_vi")
        assert w.store.user(77)["lang"] == "en"  # khách cũ giữ ngôn ngữ của mình
        for odd in ("khongco_vi", "facebook", "a" * 64, "facebook_vi_1", "../x_vi"):
            assert "MediaRemover" in await w.say(KH, "/start " + odd)

    run(tmp_path, story)


def test_unconfirmed_money_is_reminded(tmp_path):
    async def story(w):
        await w.deal(KH, GROUP)
        w.store.money_in("t", 1001, 5_000_000)
        w.store.slow_quotes(1800)
        await w.bot.flush()
        assert "đang chờ</b>" not in w.seen(ADMIN)
        with w.store.tx() as db:
            db.execute("UPDATE orders SET updated=updated-2000")
        w.tg.calls.clear()
        for _ in range(2):
            w.store.slow_quotes(1800)
        await w.bot.flush()
        assert w.seen(ADMIN).count("đang chờ</b>") == 1 and "A:v:1001" in w.seen(ADMIN)

    run(tmp_path, story)


def test_english_customer_reads_only_english(tmp_path):
    async def story(w):
        await w.tap(KH, "l:en")
        menus = [d for name, d in w.tg.calls if name == "setMyCommands"]
        assert len(menus) == 1 and "'orders'" in str(menus[0]["commands"]) and str(KH) in str(menus[0]["scope"])
        out = await w.deal(KH, GROUP, eta="2-14 ngày làm việc", days=30)
        assert "Order #1001: 5,000,000 VND" in out and "2-14 working days" in out and "30 days" in out and "đ" not in out
        assert "Amount: <b>5,000,000 VND" in await w.tap(KH, "m:1001:bank")
        w.tg.calls.clear()
        w.store.money_in("t", 1001, 2_000_000)
        await w.bot.flush()
        assert "Received 2,000,000 VND" in w.seen(KH) and "3,000,000 VND" in w.seen(KH) and "2.000.000đ" in w.seen(ADMIN)
        await w.tap(KH, "l:vi")
        assert "'don'" in str([d for name, d in w.tg.calls if name == "setMyCommands"])
        assert "giá" in (await w.tap(KH, "o:1001")).lower() and "5.000.000đ" in w.seen(KH)
        await w.tap(ADMIN, "l:en")
        assert not [1 for name, _ in w.tg.calls if name == "setMyCommands"]  # admin giữ lệnh quản trị
        await w.tap(ADMIN, "l:vi")

    run(tmp_path, story)


def test_order_number_and_cancel_are_easy(tmp_path):
    async def story(w):
        assert "https://t.me/hotro" in await w.say(KH, "/start")  # nhắn admin ngay từ màn hình đầu
        assert "không có đơn nào đang mở" in await w.say(KH, "/huy")
        await w.deal(KH, GROUP)
        for text in ("1001", "#1001", "đơn 1001", "Order #1001"):
            assert "Đơn #1001" in await w.say(KH, text), text
            out = await w.say(KH2, text)
            assert "không có đơn nào mang số này" in out and "facebook.com" not in out, text
        assert "không có đơn nào mang số này" in await w.say(KH, "9999")
        assert "Gõ số đơn" in await w.say(KH, "/search")
        out = await w.say(KH, "/huy")
        assert "muốn huỷ đơn" in out and "o:1001" in out and w.store.order(1001).state == "wait"  # chỉ hướng dẫn, chưa huỷ gì
        assert "Chờ bạn đồng ý giá" in await w.say(KH, "/don") and "chờ khách" not in w.seen(KH)
        assert "Đã có giá, chờ khách" in await w.say(ADMIN, "1001")
        assert "Đã có giá, chờ khách" in await w.say(ADMIN, "/search 1001")
        await w.tap(KH, "l:en")
        assert "Waiting for your OK" in await w.say(KH, "/orders")

    run(tmp_path, story, support="@hotro")
