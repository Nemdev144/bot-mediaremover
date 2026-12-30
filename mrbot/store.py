"""Đơn hàng, giá, tiền vào và hàng chờ thông báo, trong một tệp SQLite.

Mỗi thay đổi nằm trong một giao dịch và chỉ chạy khi đơn đang ở đúng trạng thái, nên bấm hai lần hoặc bấm nút cũ
không làm hỏng đơn. Thông báo được ghi cùng giao dịch rồi mới gửi, nên bot tắt giữa chừng vẫn gửi lại được.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

from .catalog import money

DRAFT, QUOTE, WAIT, MORE, CHECK, DOING, DONE, REFUND, REFUNDED, CANCEL = (
    "draft",  # bản cũ, không tạo thêm nữa
    "quote",  # chờ admin báo giá
    "wait",  # admin đã báo giá, chờ khách trả tiền hoặc thôi
    "more",
    "check",  # tiền đã vào đủ, chờ admin xác nhận
    "doing",  # admin đã xác nhận tiền, đang làm
    "done",
    "refund",
    "refunded",
    "cancel",
)
UNPAID = (WAIT, MORE)
OPEN = "('quote','wait','more','check','doing','refund')"
PAYPAL = "hub:paypal:"  # đầu mã của khoản trả bằng PayPal
BY_STARS = "Telegram Stars"  # nơi nhận hoàn tiền của đơn trả hết bằng sao
DAY = 86400
MAX_ORDERS = 40  # mỗi khách trong một giờ
KEEP = 14 * DAY  # giữ link và tin nhắn bao lâu sau khi đơn đóng hoặc hết bảo hành
# Cột thêm sau này, để dữ liệu của bản cũ vẫn mở được.
NEW_COLUMNS = {
    "users": {"seen": "REAL NOT NULL DEFAULT 0"},
    "prices": {"days": "INTEGER NOT NULL DEFAULT 0"},
    "orders": {
        "days": "INTEGER NOT NULL DEFAULT 0",
        "until": "REAL NOT NULL DEFAULT 0",
        "v": "INTEGER NOT NULL DEFAULT 0",  # tăng mỗi lần giá đổi, để nút của báo giá cũ hết tác dụng
        "asked": "REAL NOT NULL DEFAULT 0",  # khách chờ trả lời từ lúc nào, 0 là không chờ
        "back": "INTEGER NOT NULL DEFAULT 0",  # số tiền đã trả lại khách
        "rate": "INTEGER NOT NULL DEFAULT 0",  # tỷ giá đô lúc báo giá, để giá đô của đơn không đổi theo tỷ giá mới
    },
}
# Việc đang chờ admin: đơn đã trả tiền, tiền cần kiểm tra hoặc mới trả một phần, và đơn khách báo vẫn còn thấy mà chưa ai trả lời.
TODO = """(state IN ('check','doing','refund') OR (state IN ('wait','more') AND (claimed<>'' OR paid>0)) OR (state='done' AND
  (SELECT kind FROM events WHERE order_id=orders.id AND kind IN ('again','done','ok','reply') ORDER BY id DESC LIMIT 1)='again'))"""
TABS = {  # các mục đơn trên web admin
    "talk": "(state='quote' OR (state IN ('wait','more') AND claimed='' AND paid=0))",
    "check": "(state='check' OR (state IN ('wait','more') AND (claimed<>'' OR paid>0)))",
    "doing": "(state='doing' OR (state='done' AND asked>0))",
    "refund": "state='refund'",
    "done": "state='done'",
    "closed": "state IN ('refunded','cancel')",
    "all": "state<>'draft'",
}
TALK = "(state='quote' OR (state='wait' AND paid=0 AND claimed=''))"  # chờ báo giá hoặc chờ khách quyết định
# Mốc của đơn, giữ lại sau khi đã xoá link và chữ của khách để thống kê vẫn đúng.
STEPS = "('new','check','doing','done','refund','refunded')"
SCHEMA = """
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, lang TEXT NOT NULL DEFAULT 'vi', name TEXT NOT NULL DEFAULT '', username TEXT NOT NULL DEFAULT '',
  blocked INTEGER NOT NULL DEFAULT 0, seen REAL NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS prices(platform TEXT, key TEXT, amount INTEGER NOT NULL CHECK(amount>0), eta TEXT NOT NULL DEFAULT '', days INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(platform,key));
CREATE TABLE IF NOT EXISTS orders(
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, state TEXT NOT NULL, platform TEXT NOT NULL, key TEXT, may TEXT NOT NULL,
  link TEXT NOT NULL, sure INTEGER NOT NULL, note TEXT NOT NULL DEFAULT '', amount INTEGER NOT NULL DEFAULT 0, eta TEXT NOT NULL DEFAULT '',
  paid INTEGER NOT NULL DEFAULT 0, claimed TEXT NOT NULL DEFAULT '', refund_to TEXT NOT NULL DEFAULT '', created REAL NOT NULL, updated REAL NOT NULL,
  days INTEGER NOT NULL DEFAULT 0, until REAL NOT NULL DEFAULT 0, v INTEGER NOT NULL DEFAULT 0,
  asked REAL NOT NULL DEFAULT 0, back INTEGER NOT NULL DEFAULT 0, rate INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS stars(charge TEXT PRIMARY KEY, order_id INTEGER NOT NULL, user_id INTEGER NOT NULL, stars INTEGER NOT NULL,
  amount INTEGER NOT NULL, state TEXT NOT NULL, at REAL NOT NULL);
CREATE INDEX IF NOT EXISTS orders_user ON orders(user_id, state);
CREATE TABLE IF NOT EXISTS payments(tx TEXT PRIMARY KEY, order_id INTEGER, amount INTEGER NOT NULL, content TEXT NOT NULL, at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, order_id INTEGER NOT NULL, kind TEXT NOT NULL, text TEXT NOT NULL DEFAULT '', at REAL NOT NULL);
CREATE INDEX IF NOT EXISTS events_order ON events(order_id);
CREATE TABLE IF NOT EXISTS ratings(order_id INTEGER PRIMARY KEY, stars INTEGER NOT NULL, words TEXT NOT NULL DEFAULT '', at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS returns(id INTEGER PRIMARY KEY, order_id INTEGER NOT NULL, amount INTEGER NOT NULL, at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS cards(chat_id INTEGER NOT NULL, order_id INTEGER NOT NULL, message_id INTEGER NOT NULL, PRIMARY KEY(chat_id,order_id));
CREATE TABLE IF NOT EXISTS logins(hash TEXT PRIMARY KEY, admin INTEGER NOT NULL, until REAL NOT NULL);
CREATE TABLE IF NOT EXISTS usdt(order_id INTEGER PRIMARY KEY, due INTEGER NOT NULL, amount TEXT NOT NULL);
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

    @property
    def owed(self):
        """Tiền của khách mà mình còn giữ."""
        return max(0, self.paid - self.back)

    @property
    def over(self):
        """Phần khách trả dư, hoặc tiền vào sau khi đã hoàn: cần trả lại."""
        return max(0, self.owed - self.amount) if self.state in (CHECK, DOING, DONE) else self.owed if self.state == REFUNDED else 0


def _hash(code):
    return hashlib.sha256(str(code).encode()).hexdigest()


def _order(row):
    if row is None:
        return None
    order = Order(row)
    order["may"] = json.loads(order["may"])
    return order


class Store:
    def __init__(self, path, admins=(), first=1001):
        self.path, self.admins, self.dollar = str(path), tuple(admins), 0  # dollar: tỷ giá đô đang dùng, bot đặt khi khởi động
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with self.tx() as db:
            db.executescript(SCHEMA)
            for table, columns in NEW_COLUMNS.items():
                have = {r["name"] for r in db.execute(f"PRAGMA table_info({table})")}
                for name, kind in columns.items():
                    if name not in have:
                        db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")
                        if name == "back":
                            db.execute("UPDATE orders SET back=paid WHERE state='refunded'")
            if db.execute("PRAGMA user_version").fetchone()[0] < 1:
                self._four_steps(db)
            db.execute("UPDATE users SET seen=? WHERE seen=0", (time.time(),))
            if not db.execute("SELECT 1 FROM sqlite_sequence WHERE name='orders'").fetchone():
                db.execute("INSERT INTO sqlite_sequence(name,seq) VALUES('orders',?)", (first - 1,))

    @staticmethod
    def _four_steps(db):
        """Chuyển đơn của bản cũ sang luồng trao đổi, chốt, làm, xong. Chỉ chạy một lần."""
        db.execute("UPDATE orders SET asked=0 WHERE state<>'quote'")
        db.execute("UPDATE orders SET amount=0, v=v+1 WHERE state='quote' AND amount>0")  # khách đang trả giá: chốt lại từ đầu
        db.execute("UPDATE orders SET state='wait', v=v+1 WHERE state='offer'")
        db.execute("UPDATE orders SET state='doing' WHERE state='new'")
        db.execute("INSERT INTO returns(order_id,amount,at) SELECT id, back, updated FROM orders WHERE back>0")
        db.execute("PRAGMA user_version=1")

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
        if values.get("state") in (CHECK, DOING, DONE, REFUND, REFUNDED) and values["state"] != before.state:
            self._event(db, oid, values["state"])
        return self._get(db, oid)

    def _tell(self, db, kind, order=None, data="", admins=False, by=0):
        """`by` là admin vừa tự bấm: màn hình của người đó đã đổi rồi, không báo lại cho chính họ."""
        for chat in [a for a in self.admins if a != by] if admins else (order.user_id,):
            db.execute("INSERT INTO outbox(chat_id,kind,order_id,data) VALUES(?,?,?,?)", (chat, kind, order.id if order else None, data))

    def note(self, text, oid=None):
        """Một câu báo cho admin, kèm nút mở đơn nếu có."""
        with self.tx() as db:
            self._tell(db, "admin_note", self._get(db, oid) if oid else None, text, admins=True)

    def room(self, uid):
        """Khách còn gửi thêm link được trong giờ này không."""
        with self.tx() as db:
            return self._made(db, uid) < MAX_ORDERS

    @staticmethod
    def _made(db, uid):
        return db.execute("SELECT count(*) FROM orders WHERE user_id=? AND created>?", (uid, time.time() - 3600)).fetchone()[0]

    def add(self, uid, found, words=""):
        """Đơn mới cho một link, chờ admin báo giá. Trả về (đơn, đã có sẵn?); đơn là None nếu khách gửi quá nhiều link trong một giờ."""
        now = time.time()
        with self.tx() as db:
            old = db.execute(
                f"SELECT * FROM orders WHERE user_id=? AND link=? AND (state IN {OPEN} "
                "OR (state='done' AND until>?)) ORDER BY state='done', id DESC LIMIT 1",  # còn bảo hành thì làm lại miễn phí, không báo giá mới
                (uid, found.link, now),
            ).fetchone()
            if old:
                return _order(old), True
            if self._made(db, uid) >= MAX_ORDERS:
                return None, False
            key = found.may[0] if len(found.may) == 1 else None
            oid = db.execute(
                "INSERT INTO orders(user_id,state,platform,key,may,sure,note,link,created,updated,asked) VALUES(?,'quote',?,?,?,?,?,?,?,?,?)",
                (uid, found.platform, key, json.dumps(found.may), int(found.sure), found.note, found.link, now, now, now),
            ).lastrowid
            if words:
                self._event(db, oid, "ask", words[:500])
            order = self._get(db, oid)
            self._tell(db, "admin_quote", order, admins=True)
            return order, False

    # ----- chốt giá. `v` là lần chốt mà người bấm đang nhìn thấy.

    def quote(self, oid, v, amount, eta, days, who, key=None):
        """Admin gửi giá, hoặc sửa giá khi khách chưa trả đồng nào. Khách trả tiền là đồng ý."""
        with self.tx() as db:
            order = self._get(db, oid)
            if not order or order.v != v or order.paid or order.claimed or amount <= 0:
                return None
            values = dict(state=WAIT, amount=amount, eta=eta, days=days, v=v + 1, asked=0, key=key or order.key, rate=self.dollar)
            order = self._move(db, oid, (QUOTE, WAIT), who, f"chốt giá {amount}", **values)
            if order:
                self._event(db, oid, "quote", str(amount))
                self._tell(db, "user_quote", order)
            return order

    def deny(self, oid, v, who):
        """Admin không nhận đơn."""
        with self.tx() as db:
            order = self._get(db, oid)
            if not order or order.v != v or order.paid or order.claimed:
                return None
            order = self._move(db, oid, (QUOTE, WAIT), who, "không nhận đơn", state=CANCEL, asked=0, v=v + 1)
            if order:
                self._tell(db, "user_denied", order)
            return order

    def slow_quotes(self, after):
        """Báo admin một lần cho mỗi lượt khách chờ trả lời quá lâu."""
        with self.tx() as db:
            rows = db.execute(
                "SELECT id FROM (SELECT id, CASE WHEN state='check' THEN updated ELSE asked END AS since FROM orders) o WHERE since>0 AND since<? "
                "AND NOT EXISTS (SELECT 1 FROM events WHERE order_id=o.id AND kind='slow' AND at>=o.since) ORDER BY since",
                (time.time() - after,),
            ).fetchall()
            for row in rows:
                self._event(db, row["id"], "slow")
            if rows:
                self._tell(db, "admin_slow", data=json.dumps([r["id"] for r in rows]), admins=True)

    # ----- Telegram Stars

    def can_star(self, oid, uid, left):
        order = self.order(oid, uid)
        return bool(order and order.state in UNPAID and not order.claimed and order.left == left)

    def star_paid(self, charge, oid, uid, stars, amount):
        """Telegram báo đã trừ sao. Trả về 'paid', 'duplicate', hoặc 'back' nếu đơn không còn cần tiền và phải trả sao lại."""
        with self.tx() as db:
            if db.execute("SELECT 1 FROM stars WHERE charge=?", (charge,)).fetchone():
                return "duplicate"
            order = self._get(db, oid)
            good = order and order.user_id == uid and order.amount and order.state in (*UNPAID, CANCEL) and order.left <= amount
            db.execute(
                "INSERT INTO stars VALUES(?,?,?,?,?,?,?)", (charge, oid, uid, stars, amount, "paid" if good else "back", time.time())
            )
            return self._money(db, "stars:" + charge, oid, amount, f"{stars} sao", 0) if good else "back"

    def stars_of(self, oid):
        """Các lần trả bằng sao của một đơn mà chưa trả lại khách."""
        with self.tx() as db:
            return [dict(r) for r in db.execute("SELECT * FROM stars WHERE order_id=? AND state='paid'", (oid,))]

    def stars_to_return(self):
        with self.tx() as db:
            return [dict(r) for r in db.execute("SELECT * FROM stars WHERE state='back'")]

    def missed_star(self, charge, oid, uid, amount):
        """Khoản sao Telegram đã thu mà bot chưa ghi: 'known', 'fits' (ghi vào đơn được), hoặc 'odd' (admin phải xem)."""
        with self.tx() as db:
            if db.execute("SELECT 1 FROM stars WHERE charge=?", (charge,)).fetchone():
                return "known"
            order = self._get(db, oid)
        return "fits" if order and order.user_id == uid and order.state in UNPAID and order.left == amount else "odd"

    def once(self, oid, kind, since, tell):
        """Báo admin về đơn này một lần kể từ `since`."""
        with self.tx() as db:
            order = self._get(db, oid)
            if not order or db.execute("SELECT 1 FROM events WHERE order_id=? AND kind=? AND at>=?", (oid, kind, since)).fetchone():
                return False
            self._event(db, oid, kind)
            self._tell(db, tell, order, admins=True)
            return True

    def star_returned(self, charge):
        with self.tx() as db:
            db.execute("UPDATE stars SET state='returned' WHERE charge=?", (charge,))

    def _stars_back(self, db, order):
        """Đơn trả hết bằng sao thì sao về thẳng tài khoản khách, không cần hỏi số tài khoản."""
        total = db.execute("SELECT coalesce(sum(amount),0) FROM stars WHERE order_id=? AND state='paid'", (order.id,)).fetchone()[0]
        if not total or total < order.paid:
            return order
        return self._move(db, order.id, (REFUND,), 0, "hoàn bằng sao", refund_to=BY_STARS)

    # ----- trả tiền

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

    def set_usdt(self, oid, due, amount):
        with self.tx() as db:
            db.execute("INSERT OR REPLACE INTO usdt VALUES(?,?,?)", (oid, due, amount))

    def usdt_of(self, oid, due):
        """Số USDT đã báo khách cho đúng số tiền còn thiếu này, trống nếu chưa báo."""
        with self.tx() as db:
            row = db.execute("SELECT amount FROM usdt WHERE order_id=? AND due=?", (oid, due)).fetchone()
            return row["amount"] if row else ""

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
            return self._money(db, tx, oid, amount, content, who)

    def _money(self, db, tx, oid, amount, content, who):
        if db.execute("SELECT 1 FROM payments WHERE tx=?", (tx,)).fetchone():
            return "duplicate"
        order = self._get(db, oid) if oid else None
        if order and tx.startswith("hub:"):  # ngân hàng báo sau khi admin đã xác nhận tay đúng khoản này
            hand = db.execute(
                "SELECT tx FROM payments WHERE order_id=? AND amount=? AND tx LIKE 'tay:%' AND at>? LIMIT 1",
                (oid, amount, time.time() - 30 * DAY),
            ).fetchone()
            if hand:
                db.execute("UPDATE payments SET tx=?, content=? WHERE tx=?", (tx, content[:200], hand["tx"]))
                words = "Bạn đã xác nhận tay khoản này nên bot không cộng thêm. Nếu khách chuyển hai lần, bạn xem lại sao kê."
                self._tell(
                    db,
                    "admin_note",
                    order,
                    f"ℹ️ {'PayPal' if tx.startswith(PAYPAL) else 'Ngân hàng'} vừa báo {money(amount)} cho đơn #{oid}. {words}",
                    admins=True,
                )
                return "matched"
        known = order if order and order.amount else None  # chưa có giá thì chưa ghi tiền vào đơn được
        row = db.execute(
            "INSERT INTO payments VALUES(?,?,?,?,?)", (tx, known.id if known else None, amount, content[:200], time.time())
        ).lastrowid
        if not known:
            self._tell(db, "admin_unknown", data=json.dumps([amount, content[:200], row, order.id if order else 0]), admins=True)
            return "unknown"
        return self._credit(db, known, amount, who)

    def assign(self, row, oid, who):
        """Admin gắn một khoản chưa rõ vào đúng đơn. None nếu khoản đã gắn rồi, hoặc đơn không có hay chưa có giá."""
        with self.tx() as db:
            order = self._get(db, oid)
            found = db.execute("SELECT amount FROM payments WHERE rowid=? AND order_id IS NULL", (row,)).fetchone()
            if not found or not order or not order.amount or order.state == DRAFT:
                return None
            db.execute("UPDATE payments SET order_id=? WHERE rowid=?", (oid, row))
            return self._credit(db, order, found["amount"], who)

    def _credit(self, db, order, amount, who):
        paid = order.paid + amount
        payable = (*UNPAID, CANCEL)  # khách chuyển theo mã cũ sau khi huỷ hoặc đổi giá thì đơn vẫn nhận tiền
        if order.state not in payable:
            order = self._move(db, order.id, (order.state,), who, f"tiền vào {amount}", paid=paid)
            self._tell(db, "admin_extra", order, str(amount), admins=True, by=who)
            if order.state == REFUND and order.refund_to == BY_STARS:  # khoản này không phải sao, khách phải nhắn admin
                order = self._move(db, order.id, (REFUND,), 0, "không hoàn hết bằng sao được", refund_to="")
                self._tell(db, "user_refund", order)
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
                v=order.v + 1,
                state=MORE if order.state == MORE else WAIT,
            )
            self._tell(db, "user_short", order, str(amount))
            self._tell(db, "admin_short", order, str(amount), admins=True, by=who)
            return "short"
        order = self._move(
            db, order.id, payable, who, f"tiền vào {amount}, đủ", paid=paid, claimed="", v=order.v + 1, state=DOING if who else CHECK
        )
        self._tell(db, "user_paid" if who else "user_checking", order)
        self._tell(db, "admin_new", order, admins=True, by=who)
        return "paid"

    def confirm_money(self, oid, left, who):
        """Admin xác nhận đã nhận đủ phần còn thiếu. `left` là số admin nhìn thấy lúc bấm."""
        with self.tx() as db:
            order = self._get(db, oid)
            if order and order.state == CHECK and who:
                return self._approve(db, oid, who)
            if not order or order.state not in UNPAID or left <= 0 or order.left != left:
                return None
            # Mã gồm số tiền đã có, nên hai admin cùng bấm chỉ tính một lần.
            return self._money(db, f"tay:{oid}:{order.paid}:{order.amount}", oid, left, "admin xác nhận", who) == "paid" or None

    def approve(self, oid, who):
        """Tiền đã vào đủ, admin xác nhận thì đơn mới bắt đầu làm."""
        with self.tx() as db:
            return self._approve(db, oid, who)

    def _approve(self, db, oid, who):
        order = self._move(db, oid, (CHECK,), who, "xác nhận tiền, lên đơn", state=DOING)
        if order:
            self._tell(db, "user_paid", order)
        return order

    def finish(self, oid, who):
        with self.tx() as db:
            old = self._get(db, oid)
            until = time.time() + old.days * DAY if old and old.days else 0
            order = self._move(db, oid, (DOING,), who, "xong", state=DONE, until=until, asked=0)
            if order:
                self._tell(db, "user_done", order)  # mời chấm sao sau khi khách xác nhận đã gỡ
            return order

    def reopen(self, oid, who):
        """Khách báo vẫn còn thấy nội dung, admin làm tiếp."""
        with self.tx() as db:
            order = self._move(db, oid, (DONE,), who, "làm lại", state=DOING, asked=0)
            if order:
                self._tell(db, "user_doing", order)
            return order

    def refuse(self, oid, who):
        with self.tx() as db:
            order = self._move(db, oid, (CHECK, DOING), who, "không làm được", state=REFUND, asked=0)
            if order:
                self._tell(db, "user_failed", self._stars_back(db, order))
            return order

    def refunded(self, oid, who):
        """Đã trả lại hết. Sao chưa trả được thì coi như admin đã trả bằng cách khác."""
        with self.tx() as db:
            old = self._get(db, oid)
            order = self._move(db, oid, (REFUND,), who, "đã hoàn tiền", state=REFUNDED, back=old.paid) if old else None
            if order:
                db.execute("UPDATE stars SET state='other' WHERE order_id=? AND state='paid'", (oid,))
                self._returned(db, oid, old.owed)
                self._tell(db, "user_refunded", order, str(old.owed))
            return order

    def over_returned(self, oid, amount, who):
        """Admin đã trả lại phần khách trả dư."""
        with self.tx() as db:
            order = self._get(db, oid)
            if not order or amount <= 0 or order.over != amount:
                return None
            order = self._move(db, oid, (order.state,), who, f"trả lại phần dư {amount}", back=order.back + amount)
            if order:
                self._returned(db, oid, amount)
                self._tell(db, "user_refunded", order, str(amount))
            return order

    @staticmethod
    def _returned(db, oid, amount):
        db.execute("INSERT INTO returns(order_id,amount,at) VALUES(?,?,?)", (oid, amount, time.time()))

    def cancel(self, oid, uid):
        """Khách không làm nữa khi đã trả một phần: chuyển sang chờ hoàn tiền."""
        with self.tx() as db:
            order = self._get(db, oid)
            if not order or order.user_id != uid or not order.paid or order.claimed:
                return None
            order = self._move(db, oid, UNPAID, uid, "khách dừng", state=REFUND)
            if order:
                order = self._stars_back(db, order)
                self._tell(db, "user_refund", order)
                self._tell(db, "admin_refund", order, admins=True)
            return order

    def drop(self, oid, uid):
        """Khách huỷ đơn chưa trả đồng nào."""
        with self.tx() as db:
            order = self._get(db, oid)
            if not order or order.user_id != uid or order.paid or order.claimed:
                return None
            told = order.state == WAIT or not order.asked  # admin chưa trả lời gì thì không cần báo
            order = self._move(db, oid, (QUOTE, WAIT), uid, "khách huỷ", state=CANCEL, asked=0, v=order.v + 1)
            if order and told:
                self._tell(db, "admin_drop", order, admins=True)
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
                    f"SELECT * FROM orders WHERE user_id=? AND state IN {OPEN} ORDER BY state IN ('more','refund','wait') DESC, id DESC",
                    (uid,),
                )
            ]

    def tab(self, name, limit, skip=0):
        """Một mục đơn, cùng cách chia với web; việc cũ nhất đứng trước."""
        with self.tx() as db:
            sql = f"SELECT * FROM orders WHERE {TABS[name]} ORDER BY updated, id LIMIT ? OFFSET ?"
            return [_order(r) for r in db.execute(sql, (limit, skip))]

    def todo(self, limit=40, skip=0):
        with self.tx() as db:
            return [
                _order(r)
                for r in db.execute(
                    f"SELECT * FROM orders WHERE {TODO} ORDER BY state='check' DESC, id LIMIT ? OFFSET ?",
                    (limit, skip),
                )
            ]

    def quotes(self, limit=40, skip=0):
        """Đơn chờ báo giá hoặc đã có giá mà khách chưa trả; khách chờ trả lời lâu nhất đứng trước."""
        with self.tx() as db:
            sql = f"SELECT * FROM orders WHERE {TALK} ORDER BY asked=0, asked, id LIMIT ? OFFSET ?"
            return [_order(r) for r in db.execute(sql, (limit, skip))]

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

    @staticmethod
    def _waits(db, oid, waits=True):
        """Khách bắt đầu chờ trả lời, hoặc admin vừa trả lời."""
        db.execute(
            "UPDATE orders SET asked=CASE WHEN ? THEN CASE WHEN asked>0 THEN asked ELSE ? END ELSE 0 END WHERE id=?",
            (waits, time.time(), oid),
        )

    def events(self, oid, kinds, limit):
        """Các mốc gần nhất, cũ trước mới sau."""
        with self.tx() as db:
            marks = ",".join("?" * len(kinds))
            rows = db.execute(f"SELECT * FROM events WHERE order_id=? AND kind IN ({marks}) ORDER BY id DESC LIMIT ?", (oid, *kinds, limit))
            return [dict(r) for r in rows][::-1]

    def reply(self, oid, who, text):
        with self.tx() as db:
            order = self._get(db, oid)
            if not order or order.state == DRAFT:
                return None
            self._event(db, oid, "reply", text)
            self._touch(db, oid)
            self._waits(db, oid, False)
            self._tell(db, "user_reply", order, text)
            return order

    def again(self, oid, uid):
        """Khách báo vẫn còn thấy hoặc nội dung hiện lại: một lần cho mỗi lần admin bấm Xong."""
        with self.tx() as db:
            order = self._get(db, oid)
            if not order or order.user_id != uid or not self._can_again(db, order):
                return None
            self._event(db, oid, "again", "vẫn còn hoặc hiện lại")
            self._touch(db, oid)
            self._waits(db, oid)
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
        """Nhắc một lần đơn đã chốt giá mà khách chưa trả. Nhiều đơn chỉ nhắc đơn mới nhất."""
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
        """Báo admin một lần khi đơn chờ hoàn tiền quá lâu."""
        with self.tx() as db:
            rows = db.execute(
                "SELECT id FROM orders WHERE state='refund' AND NOT EXISTS (SELECT 1 FROM events WHERE order_id=orders.id AND kind='late') "
                "AND (SELECT max(at) FROM events WHERE order_id=orders.id AND kind='refund')<?",
                (time.time() - after,),
            ).fetchall()
            for row in rows:
                self._event(db, row["id"], "late")
                self._tell(db, "admin_late", self._get(db, row["id"]), admins=True)

    # ----- xoá dữ liệu khách

    @staticmethod
    def _wipe(db, oid):
        """Xoá link và chữ của khách; giữ số đơn, dạng, các mốc và số tiền để thống kê."""
        db.execute("UPDATE orders SET link='', note='', refund_to='', until=0, asked=0 WHERE id=?", (oid,))
        db.execute(f"DELETE FROM events WHERE order_id=? AND kind NOT IN {STEPS}", (oid,))
        db.execute("DELETE FROM cards WHERE order_id=?", (oid,))
        db.execute("DELETE FROM outbox WHERE order_id=?", (oid,))
        db.execute("UPDATE ratings SET words='' WHERE order_id=?", (oid,))
        db.execute("UPDATE payments SET content='' WHERE order_id=?", (oid,))

    def clean(self):
        """Dọn dữ liệu quá hạn. Đơn còn tiền hoặc việc dở dang thì không bao giờ đụng tới. Trả về số đơn đã dọn."""
        old = time.time() - KEEP
        with self.tx() as db:
            db.execute("DELETE FROM orders WHERE state='draft' AND updated<?", (old,))
            db.execute(
                "UPDATE orders SET state='cancel', asked=0, v=v+1 WHERE state IN ('quote','wait') AND paid=0 AND claimed='' AND updated<?",
                (old,),
            )
            rows = db.execute(
                "SELECT id FROM orders WHERE state IN ('done','refunded','cancel') AND max(updated,until)<? "
                f"AND (link<>'' OR EXISTS (SELECT 1 FROM events WHERE order_id=orders.id AND kind NOT IN {STEPS}))",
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
            db.execute(
                "UPDATE orders SET state='cancel', asked=0, v=v+1 WHERE user_id=? AND state IN ('quote','wait') AND paid=0 AND claimed=''",
                (uid,),
            )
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
                    f"SELECT count(*) AS orders, coalesce(sum(state IN {OPEN}),0) AS open, "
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

    def stats(self):
        now = time.time()
        midnight = (now + 7 * 3600) // DAY * DAY - 7 * 3600  # 0 giờ Việt Nam
        with self.tx() as db:

            def one(sql, *args):
                return db.execute(sql, args).fetchone()[0]

            return {
                "users": one("SELECT count(*) FROM users"),
                "blocked": one("SELECT count(*) FROM users WHERE blocked=1"),
                "today": one("SELECT coalesce(sum(amount),0) FROM payments WHERE at>=?", midnight),
                "total": one("SELECT coalesce(sum(amount),0) FROM payments"),
                "refunded": one("SELECT coalesce(sum(back),0) FROM orders"),
                "waiting": one("SELECT count(*) FROM outbox"),
                "quote": one(f"SELECT count(*) FROM orders WHERE {TALK}"),
                "todo": one(f"SELECT count(*) FROM orders WHERE {TODO}"),
            }

    def report(self, since=0):
        """Kết quả từ `since` tới giờ. Mỗi việc tính vào ngày nó xảy ra, nên đơn nhận tháng trước mà xong tháng này là của tháng này."""
        with self.tx() as db:

            def one(sql, *args):
                return db.execute(sql, args).fetchone()[0]

            # Chốt được là khách đã trả đủ tiền: mốc 'doing' đầu tiên ('new' ở bản cũ).
            closed = "SELECT order_id, min(at) AS at FROM events WHERE kind IN ('new','doing') GROUP BY order_id"
            last = "SELECT order_id, max(at) AS at FROM events WHERE kind=? GROUP BY order_id"
            return {
                "links": one("SELECT count(*) FROM orders WHERE state<>'draft' AND created>=?", since),
                "closed": one(f"SELECT count(*) FROM ({closed}) WHERE at>=?", since),
                "done": one(
                    f"SELECT count(*) FROM ({last}) e JOIN orders o ON o.id=e.order_id WHERE o.state='done' AND e.at>=?", "done", since
                ),
                "failed": one(
                    f"SELECT count(*) FROM ({last}) e JOIN orders o ON o.id=e.order_id WHERE o.state IN ('refund','refunded') AND e.at>=? "
                    f"AND o.id IN (SELECT order_id FROM ({closed}))",
                    "refund",
                    since,
                ),
                "doing": one("SELECT count(*) FROM orders WHERE state='doing'"),
                "money": one("SELECT coalesce(sum(amount),0) FROM payments WHERE at>=?", since),
                "back": one("SELECT coalesce(sum(amount),0) FROM returns WHERE at>=?", since),
                "ratings": one("SELECT count(*) FROM ratings WHERE at>=?", since),
                "stars": one("SELECT coalesce(avg(stars),0) FROM ratings WHERE at>=?", since),
                "top": [
                    (r["platform"], r["n"])
                    for r in db.execute(
                        "SELECT platform, count(*) AS n FROM orders WHERE state<>'draft' AND created>=? GROUP BY platform ORDER BY n DESC, platform LIMIT 3",
                        (since,),
                    )
                ],
            }

    # ----- web admin

    def login_new(self, admin, life):
        """Mã đăng nhập web dùng một lần, 32 ký tự. Lấy mã mới thì mã cũ hết tác dụng. Chỉ lưu dấu băm."""
        code = secrets.token_urlsafe(24)
        with self.tx() as db:
            db.execute("DELETE FROM logins WHERE admin=? OR until<?", (admin, time.time()))
            db.execute("INSERT INTO logins VALUES(?,?,?)", (_hash(code), admin, time.time() + life))
        return code

    def login_waiting(self, code):
        with self.tx() as db:
            return bool(db.execute("SELECT 1 FROM logins WHERE hash=? AND until>?", (_hash(code), time.time())).fetchone())

    def login_take(self, code):
        """ID admin của mã, và mã hết tác dụng ngay. None nếu mã sai, đã dùng hoặc hết hạn."""
        with self.tx() as db:
            row = db.execute("DELETE FROM logins WHERE hash=? RETURNING admin, until", (_hash(code),)).fetchone()
            return row["admin"] if row and row["until"] > time.time() else None

    def wrote(self, who, what):
        """Ghi nhật ký một việc không thuộc đơn nào."""
        with self.tx() as db:
            db.execute("INSERT INTO log(who,what,at) VALUES(?,?,?)", (who, what, time.time()))

    def log_page(self, oid=None, limit=25, skip=0):
        with self.tx() as db:
            where, args = ("WHERE order_id=?", (oid,)) if oid else ("", ())
            sql = f"SELECT order_id, who, what, at FROM log {where} ORDER BY id DESC LIMIT ? OFFSET ?"
            return [dict(r) for r in db.execute(sql, (*args, limit, skip))]

    def log_count(self):
        with self.tx() as db:
            return db.execute("SELECT count(*) FROM log").fetchone()[0]

    def payments_of(self, oid):
        with self.tx() as db:
            rows = db.execute("SELECT tx, amount, content, at FROM payments WHERE order_id=? ORDER BY at", (oid,)).fetchall()
            how = {"hub": "Ngân hàng báo", "tay": "Admin xác nhận tay", "stars": "Telegram Stars"}
            return [
                {
                    "how": "PayPal" if r["tx"].startswith(PAYPAL) else how.get(r["tx"].split(":")[0], "Khác"),
                    "amount": r["amount"],
                    "content": r["content"],
                    "at": r["at"],
                }
                for r in rows
            ]

    def paypal_of(self, oid):
        """Các khoản PayPal của một đơn: số khách trả và mã để tìm trong PayPal."""
        with self.tx() as db:
            rows = db.execute("SELECT tx, content FROM payments WHERE order_id=? AND tx LIKE ? ORDER BY at", (oid, PAYPAL + "%")).fetchall()
            return [{"id": r["tx"][len(PAYPAL) :], "usd": r["content"].rpartition(" · ")[2]} for r in rows]

    def browse(self, tab, text, limit, skip):
        """(đơn, tổng số) của một mục trên web, tìm theo số đơn, link hoặc tên khách."""
        where, args = TABS.get(tab, TABS["all"]), []
        if text:
            word = "%" + text.lstrip("#@").replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            where += (
                " AND (CAST(id AS TEXT)=? OR link LIKE ? ESCAPE '\\' OR user_id IN "
                "(SELECT id FROM users WHERE CAST(id AS TEXT)=? OR name LIKE ? ESCAPE '\\' OR username LIKE ? ESCAPE '\\'))"
            )
            args = [text.lstrip("#"), word, text, word, word]
        with self.tx() as db:
            count = db.execute(f"SELECT count(*) FROM orders WHERE {where}", args).fetchone()[0]
            sort = "asked=0, asked, id DESC" if tab == "talk" else "id DESC"
            found = db.execute(f"SELECT * FROM orders WHERE {where} ORDER BY {sort} LIMIT ? OFFSET ?", (*args, limit, skip)).fetchall()
            return [_order(r) for r in found], count

    def tab_counts(self):
        with self.tx() as db:
            return {k: db.execute(f"SELECT count(*) FROM orders WHERE {where}").fetchone()[0] for k, where in TABS.items()}

    def attention(self):
        """Những gì đang chờ admin."""
        wants = {
            "waiting": f"asked>0 AND state IN {OPEN} ORDER BY asked",
            "claimed": "(state='check' OR (claimed<>'' AND state IN ('wait','more'))) ORDER BY updated",
            "refund": "state='refund' ORDER BY updated",
            "again": "state='done' AND asked>0 ORDER BY asked",
            "doing": "state='doing' ORDER BY id",
            "over": "(state IN ('check','doing','done') AND paid-back>amount) OR (state='refunded' AND paid>back) ORDER BY id",
        }
        with self.tx() as db:
            found = {k: [_order(r) for r in db.execute(f"SELECT * FROM orders WHERE {sql} LIMIT 100")] for k, sql in wants.items()}
            sql = "SELECT rowid AS row, amount, content, at FROM payments WHERE order_id IS NULL ORDER BY at DESC LIMIT 20"
            return {**found, "unknown": [dict(r) for r in db.execute(sql)]}

    def flow(self, since, until):
        """Từng việc xảy ra trong khoảng thời gian, dạng (lúc nào, bao nhiêu). Cách tính giống report()."""
        with self.tx() as db:
            last = "SELECT max(e.at) AS at, 1 AS n FROM events e JOIN orders o ON o.id=e.order_id WHERE e.kind='{}' AND o.state IN {} {} GROUP BY o.id"
            paid = "AND o.id IN (SELECT order_id FROM events WHERE kind IN ('new','doing'))"
            wants = {
                "links": "SELECT created AS at, 1 AS n FROM orders WHERE state<>'draft'",
                "closed": "SELECT min(at) AS at, 1 AS n FROM events WHERE kind IN ('new','doing') GROUP BY order_id",
                "done": last.format("done", "('done')", ""),
                "failed": last.format("refund", "('refund','refunded')", paid),
                "money": "SELECT at, amount AS n FROM payments",
                "back": "SELECT at, amount AS n FROM returns",
            }
            return {
                k: [(r["at"], r["n"]) for r in db.execute(f"SELECT at, n FROM ({sql}) WHERE at>=? AND at<?", (since, until))]
                for k, sql in wants.items()
            }

    def began(self):
        """Lúc có đơn hoặc khoản tiền đầu tiên, 0 nếu chưa có gì."""
        with self.tx() as db:
            sql = "SELECT min(at) FROM (SELECT min(created) AS at FROM orders WHERE state<>'draft' UNION ALL SELECT min(at) FROM payments)"
            return db.execute(sql).fetchone()[0] or 0

    def platforms(self, since, until):
        """[(nền tảng, số link)] trong khoảng thời gian, nhiều trước."""
        with self.tx() as db:
            sql = "SELECT platform, count(*) AS n FROM orders WHERE state<>'draft' AND created>=? AND created<? GROUP BY platform ORDER BY n DESC, platform"
            return [(r["platform"], r["n"]) for r in db.execute(sql, (since, until))]

    def stages(self):
        """Đơn đang nằm ở bước nào, ngay lúc này."""
        with self.tx() as db:

            def one(sql):
                return dict(db.execute(f"SELECT {sql}").fetchone())

            return {
                "quote": one("count(*) AS n, coalesce(sum(asked>0),0) AS asked FROM orders WHERE state='quote'"),
                "wait": one(
                    "count(*) AS n, coalesce(sum(claimed<>''),0) AS claimed, coalesce(sum(amount-paid),0) AS money "
                    "FROM orders WHERE state IN ('wait','more')"
                ),
                "check": one("count(*) AS n, coalesce(sum(amount),0) AS money FROM orders WHERE state='check'"),
                "doing": one("count(*) AS n, coalesce(sum(amount),0) AS money FROM orders WHERE state='doing'"),
                "refund": one("count(*) AS n, coalesce(sum(paid-back),0) AS money FROM orders WHERE state='refund'"),
            }

    def people(self, text, limit, skip):
        """(khách, tổng số), ai mới vào gần đây đứng trước."""
        where, args = "1", []
        if text:
            word = "%" + text.lstrip("@").replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            where, args = "(CAST(u.id AS TEXT)=? OR u.name LIKE ? ESCAPE '\\' OR u.username LIKE ? ESCAPE '\\')", [text, word, word]
        with self.tx() as db:
            count = db.execute(f"SELECT count(*) FROM users u WHERE {where}", args).fetchone()[0]
            rows = db.execute(
                f"SELECT u.id, u.name, u.username, u.lang, u.blocked, u.seen, count(o.id) AS orders, coalesce(sum(o.state IN {OPEN}),0) AS open, "
                f"coalesce(sum(o.paid),0) AS paid FROM users u LEFT JOIN orders o ON o.user_id=u.id AND o.state<>'draft' WHERE {where} "
                "GROUP BY u.id ORDER BY u.seen DESC, u.id LIMIT ? OFFSET ?",
                (*args, limit, skip),
            ).fetchall()
            return [dict(r) for r in rows], count

    # ----- thẻ đơn trong khung chat của admin: mỗi đơn chỉ giữ một thẻ mới nhất

    def card_set(self, chat, oid, message):
        """Ghi thẻ mới nhất của đơn, trả về số tin của thẻ cũ cần xoá."""
        with self.tx() as db:
            old = db.execute("SELECT message_id FROM cards WHERE chat_id=? AND order_id=?", (chat, oid)).fetchone()
            db.execute("DELETE FROM cards WHERE chat_id=? AND message_id=?", (chat, message))
            db.execute("INSERT OR REPLACE INTO cards VALUES(?,?,?)", (chat, oid, message))
            return old["message_id"] if old and old["message_id"] != message else None

    def card_off(self, chat, message):
        """Tin này đã đổi sang màn hình khác, không còn là thẻ của đơn nào."""
        with self.tx() as db:
            db.execute("DELETE FROM cards WHERE chat_id=? AND message_id=?", (chat, message))

    def cards_of(self, oid):
        with self.tx() as db:
            return [(r["chat_id"], r["message_id"]) for r in db.execute("SELECT * FROM cards WHERE order_id=?", (oid,))]

    def card_order(self, chat, message):
        with self.tx() as db:
            row = db.execute("SELECT order_id FROM cards WHERE chat_id=? AND message_id=?", (chat, message)).fetchone()
            return row["order_id"] if row else None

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
