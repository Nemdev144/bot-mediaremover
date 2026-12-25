"""Đơn hàng, giá, tiền vào và hàng chờ thông báo, trong một tệp SQLite.

Mỗi thay đổi nằm trong một giao dịch và chỉ chạy khi đơn đang ở đúng trạng thái, nên bấm hai lần hoặc bấm nút cũ
không làm hỏng đơn. Thông báo được ghi cùng giao dịch rồi mới gửi, nên bot tắt giữa chừng vẫn gửi lại được.
"""

from __future__ import annotations

import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

DRAFT, WAIT, MORE, NEW, DOING, DONE, REFUND, REFUNDED, CANCEL = (
    "draft",
    "wait",
    "more",
    "new",
    "doing",
    "done",
    "refund",
    "refunded",
    "cancel",
)
UNPAID = (WAIT, MORE)
DAY = 86400
KEEP = 14 * DAY  # giữ link và tin nhắn bao lâu sau khi đơn đóng hoặc hết bảo hành
# Cột thêm sau này, để dữ liệu của bản cũ vẫn mở được.
NEW_COLUMNS = {
    "users": {"seen": "REAL NOT NULL DEFAULT 0"},
    "prices": {"days": "INTEGER NOT NULL DEFAULT 0"},
    "orders": {"days": "INTEGER NOT NULL DEFAULT 0", "until": "REAL NOT NULL DEFAULT 0"},
}
SCHEMA = """
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, lang TEXT NOT NULL DEFAULT 'vi', name TEXT NOT NULL DEFAULT '', username TEXT NOT NULL DEFAULT '',
  blocked INTEGER NOT NULL DEFAULT 0, seen REAL NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS prices(platform TEXT, key TEXT, amount INTEGER NOT NULL CHECK(amount>0), eta TEXT NOT NULL DEFAULT '', days INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(platform,key));
CREATE TABLE IF NOT EXISTS orders(
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, state TEXT NOT NULL, platform TEXT NOT NULL, key TEXT, may TEXT NOT NULL,
  link TEXT NOT NULL, sure INTEGER NOT NULL, note TEXT NOT NULL DEFAULT '', amount INTEGER NOT NULL DEFAULT 0, eta TEXT NOT NULL DEFAULT '',
  paid INTEGER NOT NULL DEFAULT 0, claimed TEXT NOT NULL DEFAULT '', refund_to TEXT NOT NULL DEFAULT '', created REAL NOT NULL, updated REAL NOT NULL,
  days INTEGER NOT NULL DEFAULT 0, until REAL NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS orders_user ON orders(user_id, state);
CREATE TABLE IF NOT EXISTS payments(tx TEXT PRIMARY KEY, order_id INTEGER, amount INTEGER NOT NULL, content TEXT NOT NULL, at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, order_id INTEGER NOT NULL, kind TEXT NOT NULL, text TEXT NOT NULL DEFAULT '', at REAL NOT NULL);
CREATE INDEX IF NOT EXISTS events_order ON events(order_id);
CREATE TABLE IF NOT EXISTS ratings(order_id INTEGER PRIMARY KEY, stars INTEGER NOT NULL, words TEXT NOT NULL DEFAULT '', at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS muted(user_id INTEGER PRIMARY KEY);
CREATE TABLE IF NOT EXISTS log(id INTEGER PRIMARY KEY, order_id INTEGER, who INTEGER, what TEXT, at REAL);
CREATE TABLE IF NOT EXISTS outbox(id INTEGER PRIMARY KEY, chat_id INTEGER NOT NULL, kind TEXT NOT NULL, order_id INTEGER, data TEXT NOT NULL DEFAULT '',
  tries INTEGER NOT NULL DEFAULT 0, next REAL NOT NULL DEFAULT 0);
"""


class Order(dict):
    __getattr__ = dict.__getitem__

    @property
    def left(self):
        return max(0, self.amount - self.paid)


def _order(row):
    if row is None:
        return None
    order = Order(row)
    order["may"] = json.loads(order["may"])
    return order


class Store:
    def __init__(self, path, admins=(), first=1001):
        self.path, self.admins = str(path), tuple(admins)
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with self.tx() as db:
            db.executescript(SCHEMA)
            for table, columns in NEW_COLUMNS.items():
                have = {r["name"] for r in db.execute(f"PRAGMA table_info({table})")}
                for name, kind in columns.items():
                    if name not in have:
                        db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")
            db.execute("UPDATE users SET seen=? WHERE seen=0", (time.time(),))
            if not db.execute("SELECT 1 FROM sqlite_sequence WHERE name='orders'").fetchone():
                db.execute("INSERT INTO sqlite_sequence(name,seq) VALUES('orders',?)", (first - 1,))

    @contextmanager
    def tx(self):
        db = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA secure_delete=ON")  # chữ đã xoá không còn nằm lại trong tệp
            db.execute("BEGIN IMMEDIATE")
            yield db
            if db.in_transaction:
                db.execute("COMMIT")
        except BaseException:
            if db.in_transaction:
                db.execute("ROLLBACK")
            raise
        finally:
            db.close()

    # ----- khách và giá

    def seen(self, uid, name, username):
        """Ngôn ngữ của khách; None nếu là khách mới."""
        with self.tx() as db:
            row = db.execute("SELECT lang FROM users WHERE id=?", (uid,)).fetchone()
            if row:
                db.execute("UPDATE users SET name=?, username=?, seen=? WHERE id=?", (name, username or "", time.time(), uid))
            return row["lang"] if row else None

    def set_lang(self, uid, lang, name="", username=""):
        with self.tx() as db:
            db.execute(
                "INSERT INTO users(id,lang,name,username,seen) VALUES(?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET lang=excluded.lang",
                (uid, lang, name, username or "", time.time()),
            )

    def user(self, uid):
        with self.tx() as db:
            row = db.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
        return dict(row) if row else {"id": uid, "lang": "vi", "name": str(uid), "username": "", "blocked": 0}

    def prices(self):
        with self.tx() as db:
            return {(r["platform"], r["key"]): (r["amount"], r["eta"], r["days"]) for r in db.execute("SELECT * FROM prices")}

    def set_prices(self, table):
        with self.tx() as db:
            for (platform, key), (amount, eta, days) in table.items():
                if amount is None:
                    db.execute("DELETE FROM prices WHERE platform=? AND key=?", (platform, key))
                else:
                    db.execute(
                        "INSERT OR REPLACE INTO prices(platform,key,amount,eta,days) VALUES(?,?,?,?,?)", (platform, key, amount, eta, days)
                    )

    # ----- đơn

    def order(self, oid, uid=None):
        with self.tx() as db:
            order = self._get(db, oid)
        return order if order and uid in (None, order.user_id) else None

    @staticmethod
    def _get(db, oid):
        return _order(db.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone())

    def _move(self, db, oid, states, who, what, **values):
        """Đổi đơn nếu đang ở một trong các trạng thái cho phép; trả về đơn mới hoặc None."""
        values["updated"] = time.time()
        before = self._get(db, oid)
        cols, marks = ", ".join(f"{k}=?" for k in values), ",".join("?" * len(states))
        if not db.execute(f"UPDATE orders SET {cols} WHERE id=? AND state IN ({marks})", (*values.values(), oid, *states)).rowcount:
            return None
        db.execute("INSERT INTO log(order_id,who,what,at) VALUES(?,?,?,?)", (oid, who, what, time.time()))
        if values.get("state") in (NEW, DOING, DONE, REFUND, REFUNDED) and values["state"] != before.state:
            self._event(db, oid, values["state"])
        return self._get(db, oid)

    def _tell(self, db, kind, order=None, data="", admins=False):
        for chat in self.admins if admins else (order.user_id,):
            db.execute("INSERT INTO outbox(chat_id,kind,order_id,data) VALUES(?,?,?,?)", (chat, kind, order.id if order else None, data))

    def add(self, uid, found):
        """Đơn nháp cho một link. Trả về (đơn, đã có sẵn?). None nếu khách tạo quá nhiều đơn trong một giờ."""
        now = time.time()
        with self.tx() as db:
            old = _order(
                db.execute(
                    "SELECT * FROM orders WHERE user_id=? AND link=? AND (state IN ('more','new','doing','refund') OR (state='wait' AND (paid>0 OR claimed<>''))) "
                    "ORDER BY id DESC LIMIT 1",
                    (uid, found.link),
                ).fetchone()
            )
            if old:
                return old, True
            values = (found.platform, json.dumps(found.may), int(found.sure), found.note)
            same = db.execute(
                "SELECT id FROM orders WHERE user_id=? AND link=? AND state='draft' ORDER BY id DESC LIMIT 1", (uid, found.link)
            ).fetchone()
            if same:
                db.execute("UPDATE orders SET platform=?, may=?, sure=?, note=?, updated=? WHERE id=?", (*values, now, same["id"]))
                return self._get(db, same["id"]), False
            if db.execute("SELECT count(*) FROM orders WHERE user_id=? AND created>?", (uid, now - 3600)).fetchone()[0] >= 40:
                return None, False
            oid = db.execute(
                "INSERT INTO orders(user_id,state,platform,may,sure,note,link,created,updated) VALUES(?,'draft',?,?,?,?,?,?,?)",
                (uid, *values, found.link, now, now),
            ).lastrowid
            return self._get(db, oid), False

    def pick(self, oid, uid, key):
        """Khách chọn dạng (trong các dạng hợp với link) và chốt giá hiện tại."""
        with self.tx() as db:
            order = self._get(db, oid)
            if not order or order.user_id != uid or key not in order.may or order.paid or order.claimed:
                return None
            price = db.execute("SELECT * FROM prices WHERE platform=? AND key=?", (order.platform, key)).fetchone()
            if not price:
                return None
            offer = {k: price[k] for k in ("amount", "eta", "days")}
            return self._move(db, oid, (DRAFT, WAIT), uid, "chọn " + key, state=WAIT, key=key, **offer)

    def claim(self, oid, uid, how):
        """Khách báo đã chuyển (USDT, hoặc chuyển khoản khi chưa nối báo tiền tự động)."""
        with self.tx() as db:
            order = self._get(db, oid)
            if not order or order.user_id != uid or order.claimed:
                return None
            order = self._move(db, oid, UNPAID, uid, "báo đã chuyển " + how, claimed=how)
            if order:
                self._tell(db, "admin_claim", order, admins=True)
            return order

    def unclaim(self, oid, who):
        with self.tx() as db:
            order = self._get(db, oid)
            order = self._move(db, oid, UNPAID, who, "chưa thấy tiền", claimed="") if order and order.claimed else None
            if order:
                self._tell(db, "user_not_seen", order)
            return order

    def money_in(self, tx, oid, amount, content="", who=0):
        """Ghi một lần tiền vào. Trả về 'duplicate', 'unknown', 'paid', 'short' hoặc 'extra'."""
        if amount <= 0:
            raise ValueError("amount")
        with self.tx() as db:
            if db.execute("SELECT 1 FROM payments WHERE tx=?", (tx,)).fetchone():
                return "duplicate"
            order = self._get(db, oid) if oid else None
            if order and order.state == DRAFT:
                order = None
            db.execute("INSERT INTO payments VALUES(?,?,?,?,?)", (tx, order.id if order else None, amount, content[:200], time.time()))
            if not order:
                self._tell(db, "admin_unknown", data=json.dumps([amount, content[:200]]), admins=True)
                return "unknown"
            paid = order.paid + amount
            payable = (*UNPAID, CANCEL)  # khách đã huỷ mà vẫn chuyển theo mã cũ thì đơn mở lại
            if order.state not in payable:
                order = self._move(db, order.id, (order.state,), who, f"tiền vào {amount}", paid=paid)
                self._tell(db, "admin_extra", order, str(amount), admins=True)
                return "extra"
            if paid < order.amount:
                order = self._move(
                    db,
                    order.id,
                    payable,
                    who,
                    f"tiền vào {amount}, còn thiếu",
                    paid=paid,
                    claimed="",
                    state=MORE if order.state == MORE else WAIT,
                )
                self._tell(db, "user_short", order, str(amount))
                return "short"
            order = self._move(db, order.id, payable, who, f"tiền vào {amount}, đủ", paid=paid, claimed="", state=NEW)
            self._tell(db, "user_paid", order)
            self._tell(db, "admin_new", order, admins=True)
            return "paid"

    def confirm_money(self, oid, left, who):
        """Admin xác nhận đã nhận đủ phần còn thiếu. `left` là số admin nhìn thấy lúc bấm."""
        order = self.order(oid)
        if not order or order.state not in UNPAID or left <= 0 or order.left != left:
            return None
        # Mã gồm số tiền đã có, nên hai admin cùng bấm chỉ tính một lần.
        return self.money_in(f"tay:{oid}:{order.paid}:{order.amount}", oid, left, "admin xác nhận", who) == "paid" or None

    def take(self, oid, who):
        return self._simple(oid, (NEW,), DOING, who, "nhận đơn", "user_doing")

    def finish(self, oid, who):
        with self.tx() as db:
            old = self._get(db, oid)
            until = time.time() + old.days * DAY if old and old.days else 0
            order = self._move(db, oid, (DOING,), who, "xong", state=DONE, until=until)
            if order:
                self._tell(db, "user_done", order)  # mời chấm sao sau khi khách xác nhận đã gỡ
            return order

    def reopen(self, oid, who):
        """Khách báo vẫn còn thấy nội dung, admin làm tiếp."""
        return self._simple(oid, (DONE,), DOING, who, "làm lại", "user_doing")

    def refuse(self, oid, who):
        return self._simple(oid, (NEW, DOING), REFUND, who, "không làm được", "user_failed")

    def refunded(self, oid, who):
        return self._simple(oid, (REFUND,), REFUNDED, who, "đã hoàn tiền", "user_refunded")

    def _simple(self, oid, states, to, who, what, kind):
        with self.tx() as db:
            order = self._move(db, oid, states, who, what, state=to)
            if order:
                self._tell(db, kind, order)
            return order

    def retype(self, oid, key, who):
        """Admin sửa sang dạng đắt hơn: khách phải trả thêm phần chênh."""
        with self.tx() as db:
            order = self._get(db, oid)
            price = order and db.execute("SELECT * FROM prices WHERE platform=? AND key=?", (order.platform, key)).fetchone()
            if not price or key == order.key or price["amount"] <= order.paid:
                return None
            order = self._move(
                db,
                oid,
                (NEW, DOING),
                who,
                "sửa dạng " + key,
                state=MORE,
                key=key,
                amount=price["amount"],
                eta=price["eta"],
                days=price["days"],
                sure=1,
                note="",
            )
            if order:
                self._tell(db, "user_more", order)
            return order

    def cancel(self, oid, uid):
        """Khách không làm nữa khi đã trả một phần: chuyển sang chờ hoàn tiền."""
        with self.tx() as db:
            order = self._get(db, oid)
            if not order or order.user_id != uid or not order.paid or order.claimed:
                return None
            order = self._move(db, oid, UNPAID, uid, "khách dừng", state=REFUND)
            if order:
                self._tell(db, "user_refund", order)
                self._tell(db, "admin_refund", order, admins=True)
            return order

    def drop(self, oid, uid):
        """Khách huỷ đơn chưa trả đồng nào."""
        with self.tx() as db:
            order = self._get(db, oid)
            if not order or order.user_id != uid or order.paid or order.claimed:
                return None
            return self._move(db, oid, (WAIT,), uid, "khách huỷ", state=CANCEL)

    def refund_to(self, uid, text):
        with self.tx() as db:
            row = db.execute(
                "SELECT id FROM orders WHERE user_id=? AND state='refund' ORDER BY refund_to<>'', id LIMIT 1", (uid,)
            ).fetchone()
            order = self._move(db, row["id"], (REFUND,), uid, "gửi nơi nhận hoàn tiền", refund_to=text[:300]) if row else None
            if order:
                self._tell(db, "admin_refund", order, admins=True)
            return order

    def of_user(self, uid, limit=10, skip=0):
        with self.tx() as db:
            return [
                _order(r)
                for r in db.execute(
                    "SELECT * FROM orders WHERE user_id=? AND state<>'draft' ORDER BY id DESC LIMIT ? OFFSET ?", (uid, limit, skip)
                )
            ]

    def open_of(self, uid):
        """Đơn đang mở của khách, đơn cần khách làm gì đó đứng trước."""
        with self.tx() as db:
            return [
                _order(r)
                for r in db.execute(
                    "SELECT * FROM orders WHERE user_id=? AND state IN ('wait','more','new','doing','refund') "
                    "ORDER BY state IN ('more','refund') DESC, state='wait', id DESC",
                    (uid,),
                )
            ]

    def todo(self, limit=40, skip=0):
        with self.tx() as db:
            return [
                _order(r)
                for r in db.execute(
                    "SELECT * FROM orders WHERE state IN ('new','doing','refund') OR (state IN ('wait','more') AND claimed<>'') ORDER BY id LIMIT ? OFFSET ?",
                    (limit, skip),
                )
            ]

    def recent(self, limit=30, skip=0):
        with self.tx() as db:
            return [
                _order(r) for r in db.execute("SELECT * FROM orders WHERE state<>'draft' ORDER BY id DESC LIMIT ? OFFSET ?", (limit, skip))
            ]

    def search(self, text, uid=None, limit=20):
        """Tìm theo số đơn hoặc link; admin (uid=None) tìm thêm được theo khách."""
        text = text.strip().lower().lstrip("#")
        with self.tx() as db:
            return [
                _order(r)
                for r in db.execute(
                    "SELECT o.* FROM orders o LEFT JOIN users u ON u.id=o.user_id WHERE o.state<>'draft' AND (:uid IS NULL OR o.user_id=:uid) AND "
                    "(CAST(o.id AS TEXT)=:q OR instr(lower(o.link),:q) OR (:uid IS NULL AND (CAST(o.user_id AS TEXT)=:q OR instr(lower(u.name),:q) "
                    "OR lower(u.username)=ltrim(:q,'@')))) ORDER BY o.id DESC LIMIT :n",
                    {"uid": uid, "q": text, "n": limit},
                )
            ]

    # ----- trao đổi, tiến độ, đánh giá, nhắc thanh toán

    @staticmethod
    def _event(db, oid, kind, text=""):
        db.execute("INSERT INTO events(order_id,kind,text,at) VALUES(?,?,?,?)", (oid, kind, text, time.time()))

    @staticmethod
    def _touch(db, oid):
        """Còn trao đổi thì chưa tới lúc xoá dữ liệu của đơn."""
        db.execute("UPDATE orders SET updated=? WHERE id=?", (time.time(), oid))

    def events(self, oid, kinds, limit):
        """Các mốc gần nhất, cũ trước mới sau."""
        with self.tx() as db:
            marks = ",".join("?" * len(kinds))
            rows = db.execute(f"SELECT * FROM events WHERE order_id=? AND kind IN ({marks}) ORDER BY id DESC LIMIT ?", (oid, *kinds, limit))
            return [dict(r) for r in rows][::-1]

    def ask(self, oid, uid, text):
        """Câu hỏi của khách; None nếu hỏi quá dày."""
        with self.tx() as db:
            order = self._get(db, oid)
            if not order or order.user_id != uid or order.state == DRAFT:
                return None
            recent = db.execute(
                "SELECT count(*) FROM events e JOIN orders o ON o.id=e.order_id WHERE o.user_id=? AND e.kind='ask' AND e.at>?",
                (uid, time.time() - 3600),
            ).fetchone()[0]
            if recent >= 15:
                return None
            self._event(db, oid, "ask", text)
            self._touch(db, oid)
            self._tell(db, "admin_ask", order, text, admins=True)
            return order

    def reply(self, oid, who, text):
        with self.tx() as db:
            order = self._get(db, oid)
            if not order or order.state == DRAFT:
                return None
            self._event(db, oid, "reply", text)
            self._touch(db, oid)
            self._tell(db, "user_reply", order, text)
            return order

    def progress(self, oid, who, text):
        """Admin báo tiến độ. Bấm lặp cùng một câu trong một phút chỉ gửi một lần."""
        with self.tx() as db:
            order = self._get(db, oid)
            if not order or order.state not in (NEW, DOING):
                return None
            same = "SELECT 1 FROM events WHERE order_id=? AND kind='update' AND text=? AND at>?"
            if db.execute(same, (oid, text, time.time() - 60)).fetchone():
                return None
            self._event(db, oid, "update", text)
            self._tell(db, "user_update", order, text)
            return order

    def again(self, oid, uid):
        """Khách báo vẫn còn thấy hoặc nội dung hiện lại: một lần cho mỗi lần admin bấm Xong."""
        with self.tx() as db:
            order = self._get(db, oid)
            if not order or order.user_id != uid or not self._can_again(db, order):
                return None
            self._event(db, oid, "again", "vẫn còn hoặc hiện lại")
            self._touch(db, oid)
            self._tell(db, "admin_again", order, admins=True)
            return order

    @staticmethod
    def _can_again(db, order):
        """Trong hạn bảo hành. Đơn không có bảo hành thì báo được trong lúc còn giữ link."""
        if order.state != DONE or not order.link or (order.until and order.until < time.time()):
            return False
        last = db.execute(
            "SELECT kind FROM events WHERE order_id=? AND kind IN ('again','done') ORDER BY id DESC LIMIT 1", (order.id,)
        ).fetchone()
        return not last or last["kind"] != "again"

    def can_again(self, order):
        with self.tx() as db:
            return self._can_again(db, order)

    @staticmethod
    def _confirmed(db, oid):
        last = db.execute(
            "SELECT kind FROM events WHERE order_id=? AND kind IN ('ok','again','done') ORDER BY id DESC LIMIT 1", (oid,)
        ).fetchone()
        return bool(last and last["kind"] == "ok")

    def confirmed(self, oid):
        with self.tx() as db:
            return self._confirmed(db, oid)

    def confirm(self, oid, uid):
        """Khách đã mở link và thấy nội dung không còn."""
        with self.tx() as db:
            order = self._get(db, oid)
            if not order or order.user_id != uid or order.state != DONE:
                return None
            if order.link and not self._confirmed(db, oid):
                self._event(db, oid, "ok")
            return order

    def rating(self, oid):
        with self.tx() as db:
            row = db.execute("SELECT stars FROM ratings WHERE order_id=?", (oid,)).fetchone()
            return row["stars"] if row else None

    def rate(self, oid, uid, stars):
        with self.tx() as db:
            order = self._get(db, oid)
            if not order or order.user_id != uid or order.state != DONE:
                return None
            if not db.execute("INSERT OR IGNORE INTO ratings(order_id,stars,at) VALUES(?,?,?)", (oid, stars, time.time())).rowcount:
                return None
            if stars <= 3:
                self._tell(db, "admin_rate", order, json.dumps([stars, ""]), admins=True)
            return order

    def rate_words(self, oid, uid, text):
        with self.tx() as db:
            order = self._get(db, oid)
            row = db.execute("SELECT stars FROM ratings WHERE order_id=? AND words=''", (oid,)).fetchone()
            if not order or order.user_id != uid or not row:
                return None
            db.execute("UPDATE ratings SET words=? WHERE order_id=?", (text, oid))
            self._tell(db, "admin_rate", order, json.dumps([row["stars"], text]), admins=True)
            return order

    def mute(self, uid, on):
        with self.tx() as db:
            db.execute("INSERT OR IGNORE INTO muted VALUES(?)" if on else "DELETE FROM muted WHERE user_id=?", (uid,))

    def remind(self, after):
        """Xếp lời nhắc cho đơn chưa trả đồng nào. Khách có nhiều đơn chờ chỉ bị nhắc đơn mới nhất."""
        now = time.time()
        with self.tx() as db:
            rows = db.execute(
                "SELECT id, user_id FROM orders WHERE state='wait' AND paid=0 AND claimed='' AND updated BETWEEN ? AND ? "
                "AND NOT EXISTS (SELECT 1 FROM events WHERE order_id=orders.id AND kind='remind') AND user_id NOT IN (SELECT user_id FROM muted) "
                "AND user_id NOT IN (SELECT id FROM users WHERE blocked=1) ORDER BY id DESC",
                (now - DAY, now - after),
            ).fetchall()
            told = set()
            for row in rows:
                self._event(db, row["id"], "remind")
                if row["user_id"] not in told:
                    told.add(row["user_id"])
                    self._tell(db, "user_remind", self._get(db, row["id"]))

    def late_refunds(self, after):
        """Báo admin một lần khi khách đã gửi nơi nhận mà quá lâu chưa hoàn tiền."""
        with self.tx() as db:
            rows = db.execute(
                "SELECT id FROM orders WHERE state='refund' AND refund_to<>'' AND NOT EXISTS (SELECT 1 FROM events WHERE order_id=orders.id AND kind='late') "
                "AND (SELECT max(at) FROM log WHERE order_id=orders.id AND what='gửi nơi nhận hoàn tiền')<?",
                (time.time() - after,),
            ).fetchall()
            for row in rows:
                self._event(db, row["id"], "late")
                self._tell(db, "admin_late", self._get(db, row["id"]), admins=True)

    # ----- xoá dữ liệu khách

    @staticmethod
    def _wipe(db, oid):
        """Xoá link và chữ của khách; giữ số đơn, dạng và số tiền để thống kê."""
        db.execute("UPDATE orders SET link='', note='', refund_to='', until=0 WHERE id=?", (oid,))
        db.execute("DELETE FROM events WHERE order_id=?", (oid,))
        db.execute("DELETE FROM outbox WHERE order_id=?", (oid,))
        db.execute("UPDATE ratings SET words='' WHERE order_id=?", (oid,))
        db.execute("UPDATE payments SET content='' WHERE order_id=?", (oid,))

    def clean(self):
        """Dọn dữ liệu quá hạn. Đơn còn tiền hoặc việc dở dang thì không bao giờ đụng tới. Trả về số đơn đã dọn."""
        old = time.time() - KEEP
        with self.tx() as db:
            db.execute("DELETE FROM orders WHERE state='draft' AND updated<?", (old,))
            db.execute("UPDATE orders SET state='cancel' WHERE state='wait' AND paid=0 AND claimed='' AND updated<?", (old,))
            rows = db.execute(
                "SELECT id FROM orders WHERE state IN ('done','refunded','cancel') AND max(updated,until)<? "
                "AND (link<>'' OR EXISTS (SELECT 1 FROM events WHERE order_id=orders.id))",
                (old,),
            ).fetchall()
            for row in rows:
                self._wipe(db, row["id"])
            db.execute("UPDATE payments SET content='' WHERE order_id IS NULL AND at<?", (old,))
            db.execute(
                "UPDATE users SET name='', username='' WHERE seen<? AND blocked=0 AND NOT EXISTS (SELECT 1 FROM orders WHERE user_id=users.id AND link<>'')",
                (old,),
            )
            return len(rows)

    def forget(self, uid):
        """Khách yêu cầu xoá ngay: dọn mọi đơn đã đóng, trả về số đơn còn đang mở (được giữ lại)."""
        with self.tx() as db:
            db.execute("DELETE FROM orders WHERE user_id=? AND state='draft'", (uid,))
            db.execute("UPDATE orders SET state='cancel' WHERE user_id=? AND state='wait' AND paid=0 AND claimed=''", (uid,))
            for row in db.execute("SELECT id FROM orders WHERE user_id=? AND state IN ('done','refunded','cancel')", (uid,)).fetchall():
                self._wipe(db, row["id"])
            still = db.execute("SELECT count(*) FROM orders WHERE user_id=? AND link<>''", (uid,)).fetchone()[0]
            if not still:
                db.execute("UPDATE users SET name='', username='' WHERE id=? AND blocked=0", (uid,))
            return still

    # ----- quản lý khách

    def find_user(self, text):
        text = text.strip().lstrip("@").lower()
        with self.tx() as db:
            row = db.execute(
                "SELECT * FROM users WHERE CAST(id AS TEXT)=? OR (username<>'' AND lower(username)=?)", (text, text)
            ).fetchone()
            return dict(row) if row else None

    def customer(self, uid):
        with self.tx() as db:
            return dict(
                db.execute(
                    "SELECT count(*) AS orders, coalesce(sum(state IN ('wait','more','new','doing','refund')),0) AS open, "
                    "coalesce(sum(state='done'),0) AS done, coalesce(sum(paid),0) AS paid FROM orders WHERE user_id=? AND state<>'draft'",
                    (uid,),
                ).fetchone()
            )

    def block(self, uid, blocked):
        with self.tx() as db:
            db.execute("UPDATE users SET blocked=? WHERE id=?", (int(blocked), uid))

    def is_blocked(self, uid):
        with self.tx() as db:
            return bool(db.execute("SELECT 1 FROM users WHERE id=? AND blocked=1", (uid,)).fetchone())

    def audience(self):
        with self.tx() as db:
            return len(self._audience(db))

    def _audience(self, db):
        return [r["id"] for r in db.execute("SELECT id FROM users WHERE blocked=0") if r["id"] not in self.admins]

    def broadcast(self, text):
        with self.tx() as db:
            people = self._audience(db)
            db.executemany("INSERT INTO outbox(chat_id,kind,data) VALUES(?,'broadcast',?)", [(uid, text) for uid in people])
            return len(people)

    def say_to(self, uid, text):
        """Admin trả lời một khách nhắn ngoài đơn."""
        with self.tx() as db:
            if not db.execute("SELECT 1 FROM users WHERE id=? AND blocked=0", (uid,)).fetchone():
                return False
            db.execute("INSERT INTO outbox(chat_id,kind,data) VALUES(?,'user_say',?)", (uid, text))
            return True

    def feedback(self, uid, text):
        with self.tx() as db:
            self._tell(db, "admin_feedback", data=json.dumps([uid, text]), admins=True)

    def stats(self):
        now = time.time()
        midnight = (now + 7 * 3600) // DAY * DAY - 7 * 3600  # 0 giờ Việt Nam
        with self.tx() as db:

            def one(sql, *args):
                return db.execute(sql, args).fetchone()[0]

            states = {r[0]: r[1] for r in db.execute("SELECT state, count(*) FROM orders WHERE state<>'draft' GROUP BY state")}
            return {
                "users": one("SELECT count(*) FROM users"),
                "blocked": one("SELECT count(*) FROM users WHERE blocked=1"),
                "states": {k: states[k] for k in (WAIT, MORE, NEW, DOING, DONE, REFUND, REFUNDED, CANCEL) if k in states},
                "today": one("SELECT coalesce(sum(amount),0) FROM payments WHERE at>=?", midnight),
                "week": one("SELECT coalesce(sum(amount),0) FROM payments WHERE at>=?", now - 7 * DAY),
                "total": one("SELECT coalesce(sum(amount),0) FROM payments"),
                "refunded": one("SELECT coalesce(sum(paid),0) FROM orders WHERE state='refunded'"),
                "ratings": one("SELECT count(*) FROM ratings"),
                "stars": one("SELECT coalesce(avg(stars),0) FROM ratings"),
                "waiting": one("SELECT count(*) FROM outbox"),
                "todo": one(
                    "SELECT count(*) FROM orders WHERE state IN ('new','doing','refund') OR (state IN ('wait','more') AND claimed<>'')"
                ),
            }

    # ----- hàng chờ thông báo

    def notices(self):
        with self.tx() as db:
            return [
                dict(r) for r in db.execute("SELECT * FROM outbox WHERE next<=? ORDER BY kind='broadcast', id LIMIT 100", (time.time(),))
            ]

    def notice_done(self, nid):
        with self.tx() as db:
            db.execute("DELETE FROM outbox WHERE id=?", (nid,))

    def notice_later(self, nid, wait):
        with self.tx() as db:
            db.execute("UPDATE outbox SET tries=tries+1, next=? WHERE id=?", (time.time() + wait, nid))
