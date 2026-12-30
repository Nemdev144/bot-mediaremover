"""API nội bộ cho web admin: xem và làm mọi việc của đơn, và đăng nhập web bằng nút trong bot.

Chỉ nghe trong máy chủ (tệp socket hoặc 127.0.0.1). Mỗi yêu cầu phải có chữ ký bằng WEB_SECRET và chỉ dùng được một lần.
Mọi thay đổi gọi đúng các hàm mà nút Telegram đang gọi, nên hai bên luôn khớp nhau.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import os
import re
import socket
import threading
import time
from bisect import bisect_right
from calendar import timegm
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .catalog import PLATFORMS, money, parse_price, platform_name, price_note, type_name, web_prices
from .deal import LOW_PRICE, MAX_WORDS, parse_quote
from .store import BY_STARS, CHECK, DAY, DONE, DRAFT, QUOTE, REFUND, REFUNDED, UNPAID, WAIT

log = logging.getLogger(__name__)
MAX_BODY, MAX_SKEW, LOGIN_LIFE, PAGE = 32 * 1024, 60, 300, 25
MONEY = re.compile(r"^(chốt giá |tiền vào |trả lại phần dư )(\d+)")

SPANS = {"today": 1, "7": 7, "30": 30, "90": 91, "365": 365}
PERIODS = ("today", "7", "30", "month", "90", "365", "all")


def span(name, now, first=0):
    """(đầu của từng cột biểu đồ, độ dài để lùi về kỳ trước), theo giờ Việt Nam: giờ, ngày, tuần hoặc tháng.

    'month' là từ mùng 1, so với cùng số ngày của tháng trước; 'all' là từ đơn đầu tiên (`first`), không có kỳ trước."""
    today = (now + 7 * 3600) // DAY * DAY - 7 * 3600
    if name == "today":
        return [today + h * 3600 for h in range(24)], DAY
    if name == "month":
        start = today - (time.gmtime(now + 7 * 3600).tm_mday - 1) * DAY
        return [start + i * DAY for i in range(round((today - start) / DAY) + 1)], time.gmtime(start - DAY + 7 * 3600).tm_mday * DAY
    if name == "all":
        (y0, m0), (y1, m1) = time.gmtime((first or now) + 7 * 3600)[:2], time.gmtime(now + 7 * 3600)[:2]
        months = [divmod(i, 12) for i in range(y0 * 12 + m0 - 1, y1 * 12 + m1)]
        return [timegm((y, m + 1, 1, 0, 0, 0)) - 7 * 3600 for y, m in months], now + DAY
    if name == "365":
        year, month = time.gmtime(now + 7 * 3600)[:2]
        first = [divmod(year * 12 + month - 1 - i, 12) for i in range(11, -1, -1)]
        return [timegm((y, m + 1, 1, 0, 0, 0)) - 7 * 3600 for y, m in first], 365 * DAY
    days, step = SPANS[name], 7 if name == "90" else 1
    return [today - (days - 1 - i) * DAY for i in range(0, days, step)], days * DAY


class Refuse(Exception):
    def __init__(self, status, text, **more):
        super().__init__(text)
        self.status, self.text, self.more = status, text, more


def sign(secret, stamp, nonce, method, path, body=b""):
    return hmac.new(secret.encode(), f"{stamp}\n{nonce}\n{method}\n{path}\n".encode() + body, hashlib.sha256).hexdigest()


class Web:
    def __init__(self, bot, loop):
        self.bot, self.store, self.cfg, self.loop = bot, bot.store, bot.cfg, loop
        self.used, self.lock = {}, threading.Lock()
        self.server = self._listen(self._handler())
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def _listen(self, handler):
        where = self.cfg.web_listen
        if not where.startswith("unix:"):
            host, port = where.rsplit(":", 1)
            server = ThreadingHTTPServer((host, int(port)), handler)
        else:
            path = Path(where[5:])
            path.parent.mkdir(parents=True, exist_ok=True)
            path.unlink(missing_ok=True)

            class UnixServer(ThreadingHTTPServer):
                address_family = socket.AF_UNIX

                def server_bind(self):
                    self.socket.bind(str(path))
                    os.chmod(path, 0o666)  # web admin chạy bằng người dùng khác; chữ ký mới là thứ cho phép vào
                    self.server_name, self.server_port = "bot", 0

                def get_request(self):
                    return self.socket.accept()[0], ("unix", 0)

            server = UnixServer(str(path), handler)
        server.daemon_threads = True
        return server

    def stop(self):
        self.server.shutdown()
        self.server.server_close()

    def allowed(self, headers, method, path, body):
        stamp, nonce = headers.get("X-Web-Time", ""), headers.get("X-Web-Nonce", "")
        if not stamp.isascii() or not stamp.isdigit() or not 16 <= len(nonce) <= 64 or abs(time.time() - int(stamp)) > MAX_SKEW:
            return False
        want = sign(self.cfg.web_secret, stamp, nonce, method, path, body)
        if not hmac.compare_digest(want.encode(), headers.get("X-Web-Signature", "").encode()):
            return False
        with self.lock:  # một chữ ký chỉ dùng một lần
            now = time.time()
            self.used = {n: at for n, at in self.used.items() if at > now - 2 * MAX_SKEW}
            if nonce in self.used:
                return False
            self.used[nonce] = now
        return True

    def _handler(web):  # noqa: N805
        class Handler(BaseHTTPRequestHandler):
            timeout = 10

            def log_message(self, *args):
                pass

            def reply(self, status, data):
                body = json.dumps(data, ensure_ascii=False).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def serve(self):
                size = self.headers.get("Content-Length") or "0"
                if not size.isascii() or not size.isdigit() or int(size) > MAX_BODY:
                    self.close_connection = True
                    return self.reply(413, {"error": "Nội dung quá dài."})
                body = self.rfile.read(int(size))
                if not web.allowed(self.headers, self.command, self.path, body):
                    return self.reply(401, {"error": "Chữ ký chưa đúng."})
                try:
                    self.reply(200, web.answer(self.command, self.path, body))
                except Refuse as exc:
                    self.reply(exc.status, {"error": exc.text, **exc.more})
                except Exception:
                    log.exception("web admin: lỗi ở %s", urlsplit(self.path).path)
                    self.reply(500, {"error": "Bot gặp lỗi. Thử lại sau ít phút."})

            do_GET = do_POST = serve

        return Handler

    # ----- việc

    def answer(self, method, path, body):
        url = urlsplit(path)
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        data = {}
        if query.get("who"):  # người đã bị gỡ khỏi danh sách admin thì cũng không xem được nữa
            self.who({"who": self.number(query["who"])})
        if method == "POST":
            try:
                data = json.loads(body)
            except ValueError:
                data = None
            if not isinstance(data, dict):
                raise Refuse(400, "Dữ liệu chưa đúng.")
        action = {
            "GET /login": lambda: {"ok": self.store.login_waiting(query.get("code", ""))},
            "POST /login": lambda: self.login(data),
            "GET /overview": lambda: self.overview(query.get("period", "month")),
            "GET /orders": lambda: self.orders(query),
            "GET /order": lambda: self.order(self.number(query.get("id"))),
            "GET /customers": lambda: self.customers(query),
            "GET /prices": self.prices,
            "GET /log": lambda: self.history(query),
            "POST /contact": self.contact,
            "POST /order": lambda: self.act(data, self.who(data)),
            "POST /customer": lambda: self.act_customer(data, self.who(data)),
            "POST /price": lambda: self.act_price(data, self.who(data)),
            "POST /assign": lambda: self.assign(data, self.who(data)),
        }.get(f"{method} {url.path}")
        if not action:
            raise Refuse(404, "Không có.")
        return action()

    @staticmethod
    def number(value):
        text = "" if value is None or isinstance(value, bool) else str(value)
        if not text.isascii() or not text.isdigit() or len(text) > 18:
            raise Refuse(400, "Dữ liệu chưa đúng.")
        return int(text)

    def who(self, data):
        """Admin đang bấm trên web. Người đã bị gỡ khỏi danh sách admin thì không làm được gì nữa."""
        who = data.get("who") or self.cfg.admins[0]  # đăng nhập bằng mật khẩu của chủ thì không kèm ID
        if who not in self.cfg.admins:
            raise Refuse(403, "Tài khoản này không còn là admin.", gone=True)
        return who

    def words(self, data):
        text = str(data.get("text") or "").strip()
        if not text or len(text) > MAX_WORDS:
            raise Refuse(400, f"Cần nội dung từ 1 đến {MAX_WORDS} ký tự.")
        return text

    def login(self, data):
        who = self.store.login_take(str(data.get("code") or ""))
        if who not in self.cfg.admins:
            raise Refuse(410, "Link này đã dùng hoặc hết hạn. Gõ /login trong bot để lấy link mới.")
        return {"id": who, "name": self.store.user(who)["name"][:60] or "Admin"}

    def contact(self):
        """Biểu mẫu trên website vừa có yêu cầu mới. Không kèm thông tin khách, admin mở web để xem."""
        self.store.note("📩 Website có yêu cầu liên hệ mới. Mở web admin, mục Yêu cầu để xem.")
        self.loop.call_soon_threadsafe(self.bot.wake.set)
        return {}

    # ----- xem

    def brief(self, o, users=None):
        user = users[o.user_id] if users else self.store.user(o.user_id)
        end = self.bot.deadline(o)
        return {
            "id": o.id,
            "state": o.state,
            "claimed": bool(o.claimed and o.state in UNPAID),
            "platform": o.platform,
            "name": platform_name(o.platform) + (f" · {type_name(o.platform, o.key)}" if o.key else ""),
            "link": o.link,
            "rate": (o.rate or self.cfg.usdt_rate) if self.bot.foreign(o) else 0,  # khác 0: khách xem giá bằng đô theo tỷ giá này
            "customer": {k: user[k] for k in ("id", "name", "username", "lang")},
            "amount": o.amount,
            "paid": o.paid,
            "asked": o.asked,
            "created": o.created,
            "updated": o.updated,
            "due": end,
        }

    def many(self, orders):
        users = {uid: self.store.user(uid) for uid in {o.user_id for o in orders}}
        return [self.brief(o, users) for o in orders]

    def overview(self, name):
        name, now = name if name in PERIODS else "30", time.time()
        edges, shift = span(name, now, self.store.began() if name == "all" else 0)
        flow, old = self.store.flow(edges[0], now + 1), self.store.flow(edges[0] - shift, now - shift)
        series = [{"at": a, "links": 0, "closed": 0, "done": 0, "money": 0} for a in edges]
        for kind in ("links", "closed", "done", "money"):
            for at, n in flow[kind]:
                series[bisect_right(edges, at) - 1][kind] += n
        look, stages = self.store.attention(), self.store.stages()
        late = [o for o in look["doing"] if (self.bot.deadline(o) or now + 1) < now]
        stages["doing"]["late"] = len(late)
        return {
            "period": name,
            "now": {k: sum(n for _, n in v) for k, v in flow.items()},
            "before": {k: sum(n for _, n in v) for k, v in old.items()},
            "series": series,
            "stages": stages,
            "users": self.store.stats()["users"],
            "top": [{"platform": p, "name": platform_name(p), "n": n} for p, n in self.store.platforms(edges[0], now + 1)],
            "attention": {
                **{k: self.many(look[k]) for k in ("waiting", "claimed", "refund", "over", "again")},
                "late": self.many(late),
                "unknown": look["unknown"],
            },
            "recent": self.many(self.store.recent(8)),
            "log": self.log_rows(limit=8),
            "running": int(now - self.bot.started),
        }

    def orders(self, query):
        page, text = self.number(query.get("page") or "1"), query.get("q", "").strip()[:200]
        found, count = self.store.browse(query.get("tab", "all"), text, PAGE, (max(1, page) - 1) * PAGE)
        return {"orders": self.many(found), "count": count, "page": max(1, page), "size": PAGE, "tabs": self.store.tab_counts()}

    def order(self, oid):
        o = self.store.order(oid)
        if not o or o.state == DRAFT:
            raise Refuse(410, "Không có đơn này.")
        stars = self.store.stars_of(oid)
        return {
            **self.brief(o),
            "v": o.v,
            "sure": bool(o.sure),
            "note": o.note,
            "eta": o.eta,
            "days": o.days,
            "until": o.until,
            "left": o.left,
            "owed": o.owed if o.state == REFUND else 0,
            "over": o.over,
            "how": o.claimed,
            "stars": sum(r["stars"] for r in stars),
            "byStars": o.refund_to == BY_STARS,
            "rating": self.store.rating(oid),
            "confirmed": self.store.confirmed(oid),
            "suggest": [
                {"key": k, "name": type_name(o.platform, k), "amount": p[0], "eta": p[1], "days": p[2]} for k, p in self.bot.suggestions(o)
            ]
            if o.state == QUOTE
            else [],
            "reference": [{"name": name, "price": price} for name, price in web_prices(o.platform, o.may)] if o.state == QUOTE else [],
            "talk": self.store.events(
                oid, ("ask", "reply", "quote", "again", "new", "check", "doing", "done", "ok", "refund", "refunded"), 200
            ),
            "payments": self.store.payments_of(oid),
            "log": self.log_rows(oid=oid, limit=50),
            "can": self.can(o),
        }

    @staticmethod
    def can(o):
        """Những việc làm được lúc này, giống các nút trên thẻ đơn trong bot."""
        can = ["reply"]
        if o.state in (QUOTE, WAIT) and not o.paid and not o.claimed:
            can += ["quote", "deny"]
        if o.state in UNPAID:
            can += ["got"] + (["unseen"] if o.claimed else [])
        if o.state == CHECK:
            can += ["ok", "no"]
        if o.state == "doing":
            can += ["done", "no"]
        if o.state == DONE and o.link:
            can.append("redo")
        if o.state == REFUND:
            can.append("back")
        if o.over and o.state in (CHECK, "doing", DONE, REFUNDED):
            can.append("over")
        return can

    def customers(self, query):
        page = max(1, self.number(query.get("page") or "1"))
        rows, count = self.store.people(query.get("q", "").strip()[:100], PAGE, (page - 1) * PAGE)
        for row in rows:
            row["admin"] = row["id"] in self.cfg.admins
        return {"customers": rows, "count": count, "page": page, "size": PAGE}

    def prices(self):
        have = self.store.prices()

        def one(p, k, vi):
            amount, eta, days = have.get((p, k), (0, "", 0))
            return {"key": k, "name": vi, "amount": amount, "eta": eta, "days": days}

        return {
            "platforms": [{"id": p, "name": name, "types": [one(p, k, vi) for k, vi, _ in types]} for p, (name, types) in PLATFORMS.items()]
        }

    def log_rows(self, oid=None, limit=PAGE, skip=0):
        rows, names = self.store.log_page(oid, limit, skip), {}
        for row in rows:
            who = row["who"] or 0
            if who not in names:
                names[who] = self.store.user(who)["name"] if who else "Tự động"
            row["what"] = MONEY.sub(lambda m: m[1] + money(m[2]), row["what"])
            row["name"], row["admin"] = names[who], who in self.cfg.admins
        return rows

    def history(self, query):
        page = max(1, self.number(query.get("page") or "1"))
        return {"log": self.log_rows(limit=PAGE, skip=(page - 1) * PAGE), "count": self.store.log_count(), "page": page, "size": PAGE}

    # ----- làm

    def act(self, data, who):
        oid, do, store = self.number(data.get("id")), data.get("do"), self.store
        order = store.order(oid)
        if not order or order.state == DRAFT:
            raise Refuse(410, "Không có đơn này.")
        if do == "quote":
            done = self.quote(order, data, who)
        elif do == "suggest":
            done = self.bot.sug(oid, self.number(data.get("v")), str(data.get("key")), who)
        elif do == "back":
            done = self.back(order, who, data.get("other") is True)
        else:
            actions = {
                "reply": lambda: store.reply(oid, who, self.words(data)),
                "deny": lambda: store.deny(oid, self.number(data.get("v")), who),
                "ok": lambda: store.approve(oid, who),
                "got": lambda: store.confirm_money(oid, self.number(data.get("amount")), who),
                "unseen": lambda: store.unclaim(oid, who),
                "done": lambda: store.finish(oid, who),
                "no": lambda: store.refuse(oid, who),
                "redo": lambda: store.reopen(oid, who),
                "over": lambda: store.over_returned(oid, self.number(data.get("amount")), who),
            }
            if do not in actions:
                raise Refuse(400, "Dữ liệu chưa đúng.")
            done = actions[do]()
        if not done:
            raise Refuse(409, "Đơn vừa thay đổi, việc này chưa làm. Xem lại bản mới nhất.", order=self.order(oid))
        self.told(oid)
        return self.order(oid)

    def told(self, oid):
        """Gửi tin cho khách ngay, và sửa thẻ đơn trong Telegram cho khớp."""
        self.loop.call_soon_threadsafe(self.bot.wake.set)
        asyncio.run_coroutine_threadsafe(self.bot.refresh_cards(oid), self.loop)

    def quote(self, order, data, who):
        try:
            offer = parse_quote(self.words(data), self.bot.last_offer(order), self.cfg.usdt_rate)
        except ValueError:
            raise Refuse(400, "Chưa hiểu giá này. Ví dụ: 7tr hoặc 200$, 3-10 ngày, BH 30 ngày (thấp nhất 10.000đ).") from None
        if offer[0] < LOW_PRICE and data.get("low") != offer[0]:
            raise Refuse(400, f"Giá {money(offer[0])} thấp bất thường, chưa gửi cho khách. Đúng thì bấm gửi lần nữa.", low=offer[0])
        return self.store.quote(order.id, self.number(data.get("v")), *offer, who)

    def back(self, order, who, other):
        """Đã hoàn tiền. Đơn trả bằng sao thì bot trả sao trước, trừ khi admin đã trả bằng cách khác."""
        if order.state != REFUND:
            return None
        if not other:
            for row in self.store.stars_of(order.id):
                if not asyncio.run_coroutine_threadsafe(self.bot.return_stars(row), self.loop).result(25):
                    raise Refuse(502, "Telegram chưa trả được sao. Thử lại sau ít phút, hoặc chọn đã trả bằng cách khác.", stars=True)
        return self.store.refunded(order.id, who)

    def act_customer(self, data, who):
        uid, do = self.number(data.get("id")), data.get("do")
        if do == "say":
            if not self.store.say_to(uid, self.words(data)):
                raise Refuse(409, "Khách này không còn trong bot hoặc đang bị chặn.")
            self.store.wrote(who, f"nhắn khách {uid}")
            self.loop.call_soon_threadsafe(self.bot.wake.set)
        elif do in ("block", "unblock"):
            if uid in self.cfg.admins:
                raise Refuse(400, "Không chặn được admin.")
            if not self.store.find_user(str(uid)):
                raise Refuse(410, "Không có khách này.")
            self.store.block(uid, do == "block")
            self.store.wrote(who, f"{'chặn' if do == 'block' else 'bỏ chặn'} khách {uid}")
        else:
            raise Refuse(400, "Dữ liệu chưa đúng.")
        return {}

    def act_price(self, data, who):
        platform, k = str(data.get("platform")), str(data.get("key"))
        if platform not in PLATFORMS or k not in {x for x, *_ in PLATFORMS[platform][1]}:
            raise Refuse(400, "Dữ liệu chưa đúng.")
        try:
            price = parse_price(str(data.get("text") or "").strip() or "bỏ", self.cfg.usdt_rate)
        except ValueError:
            raise Refuse(400, "Chưa hiểu giá này. Ví dụ: 1.500.000, 1-3 ngày, BH 30 ngày. Để trống là bỏ giá.") from None
        self.store.set_prices({(platform, k): price})
        self.store.wrote(who, price_note(platform, k, price))
        return self.prices()

    def assign(self, data, who):
        oid = self.number(data.get("order"))
        if not self.store.assign(self.number(data.get("row")), oid, who):
            raise Refuse(409, "Chưa gắn được: khoản này đã gắn rồi, hoặc đơn không có hay chưa có giá.")
        self.told(oid)
        return {}
