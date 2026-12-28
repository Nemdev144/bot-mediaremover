"""Chạy bot thật với Telegram giả: gõ lệnh, bấm nút, xem đúng chữ người dùng nhận được."""

import asyncio
import hashlib
import hmac
import json
import time
import urllib.error
import urllib.request
from html.parser import HTMLParser

import httpx
import pytest
from telegram import Update
from telegram.ext import Application
from telegram.request import BaseRequest

from mrbot.bot import Bot
from mrbot.commands import ADMIN_MENU, USER_MENU, USER_MENU_EN
from mrbot.config import Settings
from mrbot.payments import PATH, pay_code
from mrbot.store import Store
from mrbot.texts import T

ADMIN, KH, KH2 = 900, 11, 12
SECRET = "s" * 40
GROUP = "https://www.facebook.com/groups/123456"
BANG = "Facebook\n- Facebook cá nhân: 1tr, 1-72 giờ\n- Fanpage: 3tr\n- Group: 5.000.000đ, 2-14 ngày\n- Bài viết: 500k\nTikTok\n- Video: 1.000.000\n"


class check_html(HTMLParser):
    """Telegram từ chối cả tin nhắn nếu thẻ HTML sai, nên mọi màn hình đều phải qua đây."""

    def __init__(self, text):
        super().__init__()
        self.open = []
        self.feed(text)
        assert not self.open and "{" not in text, text
        assert text not in T["error"], "bot gặp lỗi"

    def handle_starttag(self, tag, attrs):
        assert tag in ("b", "i", "code", "pre", "a"), tag
        self.open.append(tag)

    def handle_endtag(self, tag):
        assert self.open.pop() == tag


class FakeTelegram(BaseRequest):
    def __init__(self):
        self.calls, self.n, self.blocked, self.wrong = [], 100, set(), []

    read_timeout = 5
    no_invoice, no_refund, waiting, stars, slow_down = False, "", 0, (), 0

    async def initialize(self): ...
    async def shutdown(self): ...

    async def do_request(self, url, method, request_data=None, **kw):
        name = url.rsplit("/", 1)[1]
        data = dict(request_data.parameters) if request_data else {}
        if name == "getMe":
            return self.ok({"id": 1, "is_bot": True, "first_name": "b", "username": "b"})
        if int(data.get("chat_id", 0) or 0) in self.blocked:
            return 403, json.dumps({"ok": False, "error_code": 403, "description": "Forbidden: bot was blocked by the user"}).encode()
        self.calls.append((name, data))
        if self.slow_down:
            text = f"Too Many Requests: retry after {self.slow_down}"
            return 429, json.dumps(
                {"ok": False, "error_code": 429, "description": text, "parameters": {"retry_after": self.slow_down}}
            ).encode()
        if name == "getWebhookInfo":
            return self.ok({"url": "", "has_custom_certificate": False, "pending_update_count": self.waiting})
        if name == "getStarTransactions":
            skip = int(data.get("offset", 0))
            return self.ok({"transactions": list(self.stars)[skip : skip + 100]})
        if name == "sendInvoice" and self.no_invoice:
            return 400, json.dumps({"ok": False, "error_code": 400, "description": "Bad Request: STARS_INVOICE_INVALID"}).encode()
        if name == "refundStarPayment" and self.no_refund:
            return 400, json.dumps({"ok": False, "error_code": 400, "description": "Bad Request: " + self.no_refund}).encode()
        if name == "sendInvoice":
            assert 1 <= len(data["title"]) <= 32 and 1 <= len(data["description"]) <= 255 and data["currency"] == "XTR"
        if name in ("sendMessage", "sendPhoto", "editMessageText", "sendInvoice"):
            try:
                assert len(data.get("caption", "")) <= 1024 and len(data.get("text", "")) <= 4096
                check_html(data.get("text") or data.get("caption") or "")
            except AssertionError as exc:  # thư viện Telegram nuốt mọi lỗi ở đây, nên ghi lại để feed() báo
                self.wrong.append(repr(exc))
            self.n += 1
            return self.ok({"message_id": self.n, "date": 1, "chat": {"id": int(data["chat_id"]), "type": "private"}, "text": "x"})
        return self.ok(True)

    @staticmethod
    def ok(result):
        return 200, json.dumps({"ok": True, "result": result}).encode()


class World:
    def __init__(self, tmp, **cfg):
        base = dict(token="1:x", admins=(ADMIN,), db=str(tmp / "t.db"), account_no="0123456789", account_name="CTY TEST")
        self.cfg = Settings(**{**base, **cfg})
        self.store, self.tg, self.i = Store(self.cfg.db, self.cfg.admins), FakeTelegram(), 0
        self.web = httpx.AsyncClient(transport=httpx.MockTransport(self.internet))
        self.bot = Bot(self.cfg, self.store, self.web)
        self.app = self.bot.build(Application.builder().request(self.tg).get_updates_request(FakeTelegram()))

    @staticmethod
    def internet(request):
        if "vt.tiktok.com/real" in str(request.url):
            return httpx.Response(301, headers={"location": "https://www.tiktok.com/@a/video/7234567890123456789"})
        if "vt.tiktok.com/evil" in str(request.url):
            return httpx.Response(301, headers={"location": "http://127.0.0.1:8090/x"})
        assert request.url.host in ("vt.tiktok.com", "t.me"), request.url
        return httpx.Response(404)

    async def __aenter__(self):
        await self.app.initialize()
        return self

    async def __aexit__(self, *a):
        await self.app.shutdown()
        await self.web.aclose()

    async def feed(self, uid, body):
        self.i += 1
        self.tg.calls.clear()
        await self.app.process_update(Update.de_json({"update_id": self.i, **body}, self.app.bot))
        await self.bot.flush()
        assert not self.tg.wrong, self.tg.wrong
        return self.seen(uid)

    def user(self, uid):
        return {"id": uid, "is_bot": False, "first_name": f"U<{uid}>"}

    async def say(self, uid, text):
        msg = {"message_id": self.i + 1, "date": 1, "chat": {"id": uid, "type": "private"}, "from": self.user(uid), "text": text}
        if text.startswith("/"):
            msg["entities"] = [{"type": "bot_command", "offset": 0, "length": len(text.split()[0])}]
        return await self.feed(uid, {"message": msg})

    async def tap(self, uid, data):
        return await self.feed(
            uid,
            {
                "callback_query": {
                    "id": "1",
                    "from": self.user(uid),
                    "chat_instance": "1",
                    "data": data,
                    "message": {"message_id": 5, "date": 1, "chat": {"id": uid, "type": "private"}, "text": "x"},
                }
            },
        )

    async def deal(self, uid, link, amount=5_000_000, eta="2-14 ngày", days=0):
        """Khách gửi link, admin chốt giá. Trả về màn hình giá chốt và cách trả."""
        await self.say(uid, link)
        order = self.store.of_user(uid, 1)[0]
        assert self.store.quote(order.id, order.v, amount, eta, days, ADMIN)
        return await self.tap(uid, f"o:{order.id}")

    async def pay_stars(self, uid, payload, stars, charge="c1"):
        """Telegram hỏi trước rồi báo đã trừ sao; trả về câu trả lời của bot cho lần hỏi."""
        ask = {"id": "9", "from": self.user(uid), "currency": "XTR", "total_amount": stars, "invoice_payload": payload}
        await self.feed(uid, {"pre_checkout_query": ask})
        answer = next(d for name, d in self.tg.calls if name == "answerPreCheckoutQuery")
        if answer.get("ok") in (True, "true"):
            await self.stars_taken(uid, payload, stars, charge)
            return True
        assert answer["error_message"]
        return False

    async def stars_taken(self, uid, payload, stars, charge="c1"):
        paid = {
            "currency": "XTR", "total_amount": stars, "invoice_payload": payload,
            "telegram_payment_charge_id": charge, "provider_payment_charge_id": "",
        }  # fmt: skip
        msg = {"message_id": 7, "date": 1, "chat": {"id": uid, "type": "private"}, "from": self.user(uid), "successful_payment": paid}
        return await self.feed(uid, {"message": msg})

    def seen(self, uid):
        """Chữ và nút mà người này vừa nhận."""
        out = []
        for name, d in self.tg.calls:
            if int(d.get("chat_id", 0) or 0) == uid and name.startswith(("send", "edit")):
                out.append(
                    str(d.get("text") or d.get("caption") or d.get("title") or "")
                    + " "
                    + json.dumps(d.get("reply_markup") or "", ensure_ascii=False)
                )
            if name == "answerCallbackQuery" and d.get("text"):
                out.append("ALERT " + d["text"])
        return "\n".join(out)


def run(tmp_path, story, **cfg):
    async def go():
        async with World(tmp_path, **cfg) as w:
            await w.say(ADMIN, "/start")
            await w.tap(ADMIN, "l:vi")
            await w.tap(ADMIN, "A:table")
            assert "Đã lưu 5 giá" in await w.say(ADMIN, BANG)
            for uid in (KH, KH2):
                await w.say(uid, "/start")
                await w.tap(uid, "l:vi")
            await story(w)

    asyncio.run(go())


def test_whole_order(tmp_path):
    async def story(w):
        out = await w.say(KH, GROUP)
        assert "Đã nhận link, đơn #1001" in out and "đ</b>" not in out and "m:1001" not in out  # khách chưa thấy giá nào
        assert "Link mới" in w.seen(ADMIN) and "A:price:1001:0" in w.seen(ADMIN)
        assert "A:sug:1001:0:group" in await w.tap(ADMIN, "A:price:1001:0")
        assert "ALERT" in await w.tap(KH2, "o:1001")  # đơn của người khác
        await w.tap(ADMIN, "A:sug:1001:0:group")
        assert "Đơn #1001: giá chốt 5.000.000đ" in w.seen(KH) and pay_code(1001) not in w.seen(KH)
        assert pay_code(1001) in await w.tap(KH, "m:1001:bank")
        assert "Đang kiểm tra" in await w.tap(KH, "c:1001:bank:5000000")
        assert "cần kiểm tra" in w.seen(ADMIN)
        await w.tap(ADMIN, "A:ask:got:1001:5000000")
        out = await w.tap(ADMIN, "A:got:1001:5000000")
        assert "5.000.000đ, đã trả đủ" in out and "đã trả đủ 5" not in w.seen(ADMIN) and GROUP in out and "Đã nhận đủ tiền" in w.seen(KH)
        assert "ALERT" in await w.tap(ADMIN, "A:got:1001:5000000")
        assert "1001" in await w.say(ADMIN, "/viec")
        assert w.store.order(1001).state == "doing" and "ALERT" in await w.tap(ADMIN, "A:take:1001")  # nút của bản trước
        await w.tap(ADMIN, "A:ask:done:1001")
        await w.tap(ADMIN, "A:done:1001")
        assert "đã xong" in w.seen(KH)
        assert "Hoàn thành" in await w.say(KH, "/don")
        assert "Không có đơn" in await w.say(ADMIN, "/viec")

    run(tmp_path, story)


def test_part_payment_then_stop(tmp_path):
    async def story(w):
        await w.deal(KH, GROUP)
        w.store.money_in("t1", 1001, 1_000_000)
        assert "x:1001" in await w.tap(KH, "o:1001") and "4.000.000đ" in w.seen(KH)
        assert "ALERT" in await w.tap(ADMIN, "A:price:1001:2")  # đã nhận tiền thì giá không đổi được nữa
        await w.tap(KH, "x:1001")
        assert "Chờ hoàn tiền" in await w.tap(KH, "xx:1001")
        await w.say(KH, "Vietcombank 0011 NGUYEN A")
        assert "Vietcombank 0011" in w.seen(ADMIN)
        await w.tap(ADMIN, "A:back:1001")
        assert "Đã hoàn 1.000.000đ" in w.seen(KH)

    run(tmp_path, story)


def test_every_kind_of_link(tmp_path):
    async def story(w):
        assert "chưa thấy link" in await w.say(KH, "xin chào")
        assert "trang chung" in await w.say(KH, "https://facebook.com/")
        assert w.store.of_user(KH) == []
        for link, name in (
            ("https://www.instagram.com/abc/", "Instagram"),  # chưa có giá gợi ý
            ("https://www.linkedin.com/in/a", "Trang khác"),
            ("https://vt.tiktok.com/evil/", "TikTok"),  # không được đi tới địa chỉ nội bộ
        ):
            assert "Đã nhận link" in await w.say(KH, link), link
            assert "Link mới" in w.seen(ADMIN) and name in w.seen(ADMIN) and "A:price:" in w.seen(ADMIN), link
        assert "linkedin.com" in await w.say(ADMIN, "#1002") and "mở link xem trước" in w.seen(ADMIN)
        assert await w.say(KH, "https://vt.tiktok.com/real/") and "TikTok · Video" in w.seen(ADMIN)
        assert w.store.order(1004).link.startswith("https://www.tiktok.com/@a/video")
        assert "Paste a new link" in await w.tap(KH, "l:en")
        assert "In discussion" in await w.say(KH, "/orders")

    run(tmp_path, story)


def test_customer_cannot_use_admin(tmp_path):
    async def story(w):
        for text in ("/admin", "/baogia", "💬 Đang trao đổi", "/viec", "/gia", "📊 Thống kê", "🔧 Đang làm", "#1001"):
            out = await w.say(KH, text)
            assert "A:" not in out and "Menu admin" not in out
        await w.deal(KH, GROUP)
        await w.tap(KH, "A:got:1001:5000000")
        await w.tap(KH, "A:pt:facebook:group")
        for data in ("A:sug:1001:2:group", "A:price:1001:2", "A:reply:1001", "A:v:1001", "A:deny:1001:1"):
            await w.tap(KH, data)
        await w.say(KH, "10k")
        assert w.store.order(1001).state == "wait" and w.store.prices()["facebook", "group"][0] == 5_000_000

    run(tmp_path, story)


def test_admin_prices(tmp_path):
    async def story(w):
        assert "5/" in await w.say(ADMIN, "/gia")
        await w.tap(ADMIN, "A:pp:youtube")
        await w.tap(ADMIN, "A:pt:youtube:vid")
        assert "Chưa hiểu" in await w.say(ADMIN, "1.500k")
        assert "Đã lưu" in await w.say(ADMIN, "1tr5, 1-3 ngày")
        assert w.store.prices()["youtube", "vid"] == (1_500_000, "1-3 ngày", 0)
        await w.tap(ADMIN, "A:pt:youtube:vid")
        await w.say(ADMIN, "bỏ")
        assert ("youtube", "vid") not in w.store.prices()
        await w.deal(KH, GROUP)
        assert "#1001" in await w.say(ADMIN, "#1001")
        assert "1001" in await w.say(ADMIN, "📋 Tất cả đơn")

    run(tmp_path, story)


def test_usdt_and_not_seen(tmp_path):
    async def story(w):
        await w.deal(KH, GROUP)
        assert "m:1001:usdt" in await w.tap(KH, "o:1001")
        assert "192.311" in await w.tap(KH, "m:1001:usdt")
        await w.tap(KH, "c:1001:usdt:5000000")
        assert "192.311 USDT" in w.seen(ADMIN)
        await w.tap(ADMIN, "A:unseen:1001")
        assert "Chưa thấy tiền" in w.seen(KH)
        assert w.store.order(1001).claimed == ""

    run(tmp_path, story, usdt_address="Txyz", usdt_rate=26000)


def test_hub_money(tmp_path):
    def post(port, secret=SECRET, **data):
        body = json.dumps({"currency": "VND", "sandbox": False, "content": "ck", **data}).encode()
        ts = str(int(time.time()))
        sig = hmac.new(secret.encode(), ts.encode() + b"." + body, hashlib.sha256).hexdigest()
        req = urllib.request.Request(f"http://127.0.0.1:{port}{PATH}", body, {"X-Hub-Timestamp": ts, "X-Hub-Signature": sig})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.loads(r.read())["result"]
        except urllib.error.HTTPError as e:
            return e.code, ""

    async def story(w):
        await w.deal(KH, GROUP)
        assert "c:1001" not in await w.tap(KH, "m:1001:")
        await w.bot.start(w.app)
        try:
            code = pay_code(1001).lower()[5:] + "ct123"
            send = lambda **kw: asyncio.to_thread(post, w.bot.receiver.port, **kw)  # noqa: E731
            assert (await send(secret="x" * 40, transaction_id="0", amount=5_000_000, code=code))[0] == 401
            assert (await send(transaction_id="0", amount=5_000_000, code=code, currency="USDT"))[0] == 422
            assert (await send(transaction_id="0", amount=5_000_000, code=code, sandbox=True))[1] == "sandbox ignored"
            assert w.store.order(1001).paid == 0
            assert (await send(transaction_id="1", amount=2_000_000, code=code))[1] == "short"
            assert (await send(transaction_id="1", amount=2_000_000, code=code))[1] == "duplicate"
            w.tg.calls.clear()
            assert (await send(transaction_id="2", amount=3_000_000, code=code))[1] == "paid"
            for _ in range(50):
                if "Khách đã trả đủ" in w.seen(ADMIN):
                    break
                await asyncio.sleep(0.05)
            assert "Khách đã trả đủ" in w.seen(ADMIN) and GROUP in w.seen(ADMIN)
            assert (await send(transaction_id="3", amount=9000, code="999"))[1] == "unknown"
            assert (await send(transaction_id="4", amount=9000, code=code))[1] == "extra"
        finally:
            await w.bot.stop(w.app)

    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    run(tmp_path, story, hub_secret=SECRET, http_port=port)


def test_admin_notice_waits_until_admin_opens_bot(tmp_path):
    async def story(w):
        await w.deal(KH, GROUP)
        w.tg.blocked.add(ADMIN)
        w.store.money_in("t", 1001, 5_000_000)
        await w.bot.flush()
        w.tg.blocked.clear()
        with w.store.tx() as db:
            db.execute("UPDATE outbox SET next=0")
        w.tg.calls.clear()
        await w.bot.flush()
        assert "Khách đã trả đủ" in w.seen(ADMIN) and not w.store.notices()

    run(tmp_path, story)


def test_test_mode(tmp_path):
    async def story(w):
        assert "đang chạy thử" in await w.say(KH, GROUP)
        assert "đang chạy thử" in await w.tap(KH, "T:1001:5000000")
        await w.deal(ADMIN, GROUP)
        out = await w.tap(ADMIN, "m:1001:")
        assert "KHÔNG CHUYỂN TIỀN" in out and "T:1001:5000000" in out
        assert "Khách đã trả đủ" in await w.tap(ADMIN, "T:1001:5000000")

    run(tmp_path, story, test=True)


def test_fake_payment_button_is_dead_outside_test_mode(tmp_path):
    async def story(w):
        await w.deal(KH, GROUP)
        assert "T:1001" not in await w.tap(KH, "m:1001:")
        assert "ALERT" in await w.tap(KH, "T:1001:5000000")
        assert w.store.order(1001).state == "wait"

    run(tmp_path, story)


def test_customer_commands(tmp_path):
    async def story(w):
        assert "Cách dùng" in await w.say(KH, "/help") and "Lệnh admin" not in w.seen(KH)
        assert "Lệnh admin" in await w.say(ADMIN, "/help")
        await w.deal(KH, GROUP)
        assert "Đang mở: 1" in await w.say(KH, "/profile")
        assert "o:1001" in await w.say(KH, "/search 1001")
        assert "Không tìm thấy" in await w.say(KH2, "/search 1001")
        assert "Không tìm thấy" in await w.say(KH, "/search U<11")  # khách không tìm được theo khách khác
        assert "viết góp ý" in await w.say(KH, "/feedback")
        await w.say(KH, "bot <b>hay")
        assert "bot &lt;b&gt;hay" in w.seen(ADMIN)
        await w.say(KH2, "/feedback")
        await w.say(KH2, "/cancel")
        await w.say(KH2, "abc")
        assert w.seen(ADMIN) == ""
        assert '"f"' in await w.say(KH, "/support")

    run(tmp_path, story)


def test_admin_commands(tmp_path):
    async def story(w):
        for text in ("/stats", "/admin_ping", "/admin_user 12", "/admin_block 12", "/admin_broadcast x"):
            await w.say(KH, text)
            assert not w.store.is_blocked(12) and "Thống kê" not in w.seen(KH) and "ID: " not in w.seen(KH)
        await w.deal(KH, GROUP)
        w.store.money_in("t", 1001, 5_000_000)
        assert "Tiền vào: <b>5.000.000đ" in await w.say(ADMIN, "/stats")
        assert "đang chạy" in await w.say(ADMIN, "/admin_ping")
        assert "A:v:1001" in await w.say(ADMIN, "/search U<11")
        assert "Đã trả: 5.000.000đ" in await w.say(ADMIN, "/admin_user 11")
        assert "Đã chặn" in await w.say(ADMIN, "/admin_block 12")
        assert await w.say(KH2, "/start") == ""
        assert "Không chặn được" in await w.say(ADMIN, f"/admin_block {ADMIN}")
        assert "<b>1</b> khách" in await w.say(ADMIN, "/admin_broadcast Chào\ncả nhà")
        await w.tap(ADMIN, "A:cast:yes")
        assert "Chào\ncả nhà" in w.seen(KH) and w.seen(KH2) == ""
        await w.tap(ADMIN, "A:cast:yes")
        assert "Chào" not in w.seen(KH)
        await w.say(ADMIN, "/admin_unblock 12")
        assert "Facebook" in await w.say(KH2, "/start")
        await w.tap(ADMIN, "A:pt:facebook:group")
        await w.say(ADMIN, "/viec")
        await w.say(ADMIN, "10k")
        assert w.store.prices()["facebook", "group"][0] == 5_000_000

    run(tmp_path, story)


FB = "https://www.facebook.com/"


async def one_of_each(w):
    """Một đơn ở mỗi trạng thái cho khách KH."""
    ids = {}

    async def new(name, link=GROUP):
        await w.deal(KH, f"{link}{len(ids)}")
        ids[name] = max(o.id for o in w.store.of_user(KH, 1))
        return ids[name]

    async def paid(name):
        oid = await new(name)
        assert w.store.money_in(name, oid, 5_000_000) == "paid"
        return oid

    await new("wait")
    w.store.drop(await new("cancel"), KH)
    w.store.money_in("part", await new("part"), 1_000_000)
    w.store.claim(await new("claimed"), KH, "bank")
    await paid("doing")
    done = await paid("done")
    w.store.finish(done, ADMIN)
    w.store.refuse(await paid("refund"), ADMIN)
    back = await paid("refunded")
    w.store.refuse(back, ADMIN)
    w.store.refunded(back, ADMIN)
    await w.say(KH, f"{FB}ten.trang{len(ids)}")  # chưa rõ là cá nhân hay Fanpage
    ids["quote"] = w.store.of_user(KH, 1)[0].id
    await w.bot.flush()
    return ids


def buttons_in(w, uid):
    found = []
    for name, d in w.tg.calls:
        markup = d.get("reply_markup")
        if int(d.get("chat_id", 0) or 0) == uid and name.startswith(("send", "edit")) and markup:
            markup = json.loads(markup) if isinstance(markup, str) else markup
            for row in markup.get("inline_keyboard", []):
                for b in row:
                    assert len(b["text"]) <= 64 and len(b.get("callback_data", "").encode()) <= 64, b
                    found += [b["callback_data"]] if "callback_data" in b else []
    return found


@pytest.mark.parametrize("who,lang", [(KH, "vi"), (KH, "en"), (ADMIN, "vi")])
def test_press_every_button_everywhere(tmp_path, who, lang):
    """Gõ mọi lệnh trong menu, bấm mọi nút hiện ra, bấm tiếp mọi nút của màn hình sau đó."""

    async def story(w):
        await one_of_each(w)
        await w.tap(who, "l:" + lang)
        names = ["menu", "cancel", "xyz"] + [n for n, _ in USER_MENU + USER_MENU_EN + (ADMIN_MENU if who == ADMIN else [])]
        names += ["admin_user 11", "admin_ping", "admin_broadcast hi", "admin_user", "admin_block"] if who == ADMIN else []
        todo, seen = [], set()
        for name in [*names, "search facebook", "search zzz"]:
            assert await w.say(who, "/" + name), name
            todo += buttons_in(w, who)
        while todo:
            data = todo.pop(0)
            if data in seen:
                continue
            seen.add(data)
            out = await w.tap(who, data)
            assert any(name == "answerCallbackQuery" for name, _ in w.tg.calls), data
            assert out, data  # nút nào cũng phải có phản hồi
            todo += buttons_in(w, who)
        assert len(seen) > (60 if who == ADMIN else 25), len(seen)

    run(tmp_path, story, usdt_address="Txyz", usdt_rate=26000, support="@hotro", website="https://example.org", stars_rate=338)


def test_every_state_reads_well(tmp_path):
    async def story(w):
        ids = await one_of_each(w)
        want = {
            "quote": "Đã nhận link",
            "wait": "giá chốt",
            "cancel": "Đã huỷ",
            "part": "Còn thiếu <b>4.000.000đ",
            "claimed": "Đang kiểm tra tiền",
            "doing": "🔧 Xử lý",
            "done": "✅ Hoàn tất",
            "refund": "Chờ hoàn tiền",
            "refunded": "Đã hoàn tiền",
        }
        for name, text in want.items():
            assert text in await w.tap(KH, f"o:{ids[name]}"), name
        assert "›" in await w.say(KH, "/don") and "ol:1" in w.seen(KH)
        assert "ol:0" in await w.tap(KH, "ol:1")

    run(tmp_path, story)


def test_cancelled_order_reopens_when_money_arrives(tmp_path):
    async def story(w):
        await w.deal(KH, GROUP)
        assert "ALERT" in await w.tap(KH2, "d:1001")
        assert "Giá đã chốt <b>5.000.000đ</b> sẽ mất" in await w.tap(KH, "d:1001") and "o:1001" in w.seen(KH)
        assert (
            "ALERT" in await w.tap(KH2, "dy:1001:1") and "ALERT" in await w.tap(KH, "dy:1001") and "ALERT" in await w.tap(KH, "dy:1001:0")
        )
        assert w.store.order(1001).state == "wait"
        assert "Đã huỷ" in await w.tap(KH, "dy:1001:1")
        assert "ALERT" in await w.tap(KH, "d:1001") and "ALERT" in await w.tap(KH, "dy:1001:2")
        assert w.store.money_in("t", 1001, 5_000_000) == "paid"
        await w.bot.flush()
        assert "Khách đã trả đủ" in w.seen(ADMIN)
        assert "ALERT" in await w.tap(KH, "d:1001")

    run(tmp_path, story)


def test_buttons_from_an_old_database(tmp_path):
    async def story(w):
        for data in (
            "A:v:77",
            "A:take:77",
            "A:ask:got:77:5",
            "A:price:77:0",
            "A:sug:77:0:page",
            "A:deal:77:1",
            "ok:77:1",
            "bid:77:1",
            "rq:77",
            "o:77",
            "k:77:me",
            "c:77:bank:1",
            "",
            "zzz",
            "o:x",
        ):
            assert "ALERT" in await w.tap(ADMIN, data), data

    run(tmp_path, story)


@pytest.mark.parametrize("bad", ["x", "MRPAY00010010", "0001001"])
def test_mistyped_code(bad):
    from mrbot.payments import order_from_code

    assert order_from_code(bad) is None or pay_code(1001).endswith(bad[-8:])
