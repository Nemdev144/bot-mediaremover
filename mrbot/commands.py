"""Các lệnh gõ tay của khách và admin."""

from __future__ import annotations

import csv
import io
import time
from html import escape

from telegram import BotCommand, InlineKeyboardButton
from telegram.ext import CommandHandler

from .catalog import money
from .store import DAY
from .texts import ICON, state, t

USER_MENU = [
    ("start", "Gửi link cần gỡ"),
    ("don", "Đơn của tôi"),
    ("chinhsach", "Hoàn tiền, bảo hành, dữ liệu"),
    ("search", "Tìm đơn"),
    ("profile", "Thông tin tài khoản"),
    ("help", "Hướng dẫn"),
    ("support", "Liên hệ hỗ trợ"),
    ("feedback", "Gửi góp ý"),
    ("ngonngu", "Ngôn ngữ / Language"),
]
USER_MENU_EN = [
    ("start", "Send a link to remove"),
    ("orders", "My orders"),
    ("policy", "Refunds, warranty, data"),
    ("search", "Find an order"),
    ("profile", "My account"),
    ("help", "How it works"),
    ("support", "Contact support"),
    ("feedback", "Send feedback"),
    ("language", "Language / Ngôn ngữ"),
]
ADMIN_MENU = [("viec", "Admin: đơn cần làm"), ("gia", "Admin: bảng giá"), ("stats", "Admin: thống kê"), ("admin", "Admin: bảng quản trị")]
ADMIN_HELP = """<b>Lệnh admin</b>
/admin bảng quản trị
/viec đơn cần làm
/gia bảng giá
/stats thống kê đơn và tiền
/search số đơn, link hoặc tên khách
/admin_user ID hoặc @username: xem một khách
/admin_block ID: chặn khách
/admin_unblock ID: bỏ chặn
/admin_broadcast nội dung: gửi thông báo cho mọi khách
/admin_export tải danh sách đơn (Excel mở được)
/admin_ping kiểm tra bot
Gõ <code>#1001</code> để mở đơn 1001."""


def menu(items):
    return [BotCommand(name, text) for name, text in items]


def argument(update):
    """Phần chữ sau tên lệnh, giữ nguyên xuống dòng."""
    parts = (update.message.text or "").split(maxsplit=1)
    return parts[1].strip() if len(parts) > 1 else ""


def cell(value):
    text = str(value)
    return "'" + text if text[:1] in "=+-@\t\r" else text  # Excel không được hiểu chữ của khách là công thức


class Commands:
    def add_commands(self, app, private, admin):
        for names, action in (
            (["help", "huongdan"], self.cmd_guide),
            ("menu", self.cmd_start),
            ("profile", self.cmd_profile),
            ("search", self.cmd_search),
            (["support", "lienhe"], self.cmd_support),
            ("feedback", self.cmd_feedback),
            (["chinhsach", "policy"], self.cmd_policy),
            (["cancel", "huy"], self.cmd_cancel),
        ):
            app.add_handler(CommandHandler(names, action, private))
        for name, action in (
            ("stats", self.cmd_stats),
            ("admin_user", self.cmd_user),
            ("admin_block", self.cmd_block),
            ("admin_unblock", self.cmd_block),
            ("admin_broadcast", self.cmd_broadcast),
            ("admin_export", self.cmd_export),
            ("admin_ping", self.cmd_ping),
        ):
            app.add_handler(CommandHandler(name, action, private & admin))

    # ----- khách

    async def cmd_guide(self, update, ctx):
        await self.show(
            update,
            t(self.lang(update), "guide") + ("\n\n" + ADMIN_HELP if self.is_admin(update) else ""),
            [[InlineKeyboardButton("⚙️ Quản trị", callback_data="A:home")]] if self.is_admin(update) else self.home_row(self.lang(update)),
        )

    def home_row(self, lang):
        return [[InlineKeyboardButton(t(lang, "home_btn"), callback_data="h")]]

    async def cmd_profile(self, update, ctx):
        lang, user = self.lang(update), update.effective_user
        info = self.store.customer(user.id)
        await self.show(
            update,
            t(lang, "profile", name=escape(user.full_name), id=user.id, orders=info["orders"], open=info["open"], done=info["done"]),
            [[InlineKeyboardButton(t(lang, "mine"), callback_data="ol:0")], *self.home_row(lang)],
        )

    async def cmd_search(self, update, ctx):
        lang, query, admin = self.lang(update), argument(update), self.is_admin(update)
        if not query:
            return await self.show(update, t(lang, "search_how"))
        orders = self.store.search(query, None if admin else update.effective_user.id)
        await self.show(
            update,
            t(lang, "found" if orders else "not_found"),
            [[InlineKeyboardButton(self.line(o, lang), callback_data=("A:v:" if admin else "o:") + str(o.id))] for o in orders]
            + ([] if orders else self.home_row(lang)),
        )

    async def cmd_support(self, update, ctx):
        lang = self.lang(update)
        buttons = [[InlineKeyboardButton(t(lang, "human_btn"), callback_data="f")]]
        if self.cfg.support:
            buttons.append([self.contact(lang)])
        if self.cfg.website:
            buttons.append([InlineKeyboardButton(t(lang, "site_btn"), url=self.cfg.website)])
        await self.show(update, t(lang, "support_text"), buttons + self.home_row(lang))

    async def cmd_policy(self, update, ctx, oid=""):
        lang = self.lang(update)
        last = [[InlineKeyboardButton(t(lang, "back"), callback_data="o:" + oid)]] if oid.isdigit() else self.home_row(lang)
        await self.show(update, t(lang, "policy"), [[InlineKeyboardButton(t(lang, "wipe_btn"), callback_data="w")], *last])

    async def cmd_feedback(self, update, ctx):
        text = argument(update)
        if text:
            return await self.send_feedback(update, ctx, text)
        ctx.user_data["typing"] = "feedback"
        await self.show(update, t(self.lang(update), "feedback_ask"))

    async def send_feedback(self, update, ctx, text):
        lang, now = self.lang(update), time.time()
        ctx.user_data.pop("typing", None)
        sent = [at for at in ctx.user_data.get("feedback_at", []) if now - at < 3600]
        if len(sent) >= 15:
            return await self.show(update, t(lang, "feedback_wait"), self.home_row(lang))
        ctx.user_data["feedback_at"] = [*sent, now]
        self.store.feedback(update.effective_user.id, text[:1500])
        self.wake.set()
        await self.show(update, t(lang, "feedback_done"), self.home_row(lang))

    async def cmd_cancel(self, update, ctx):
        ctx.user_data.clear()
        await self.home(update, ctx, self.lang(update))

    # ----- admin

    async def cmd_stats(self, update, ctx):
        s = self.store.stats()
        lines = "\n".join(f"{ICON[k]} {state('vi', k)}: {n}" for k, n in s["states"].items()) or "Chưa có đơn."
        await self.show(
            update,
            f"📊 <b>Thống kê</b>\n👥 Khách: {s['users']} (đang chặn {s['blocked']})\n\n<b>Đơn</b> · cần làm {s['todo']}\n{lines}\n\n<b>Tiền vào</b>\nHôm nay: {money(s['today'])}\n"
            f"7 ngày: {money(s['week'])}\nTổng: {money(s['total'])}\nĐã hoàn: {money(s['refunded'])}"
            + (f"\n\n⭐ Đánh giá: {s['stars']:.1f}/5 ({s['ratings']} lượt)".replace(".", ",") if s["ratings"] else ""),
            [[InlineKeyboardButton("🔄 Làm mới", callback_data="A:stats"), InlineKeyboardButton("⚙️ Quản trị", callback_data="A:home")]],
        )

    async def cmd_user(self, update, ctx):
        user = self.store.find_user(argument(update))
        if not user:
            return await self.show(
                update, "Không thấy khách này. Ví dụ: <code>/admin_user 123456789</code> hoặc <code>/admin_user @ten</code>"
            )
        info = self.store.customer(user["id"])
        name = f'<a href="tg://user?id={user["id"]}">{escape(user["name"] or "Khách")}</a>' + (
            f" @{escape(user['username'])}" if user["username"] else ""
        )
        await self.show(
            update,
            f"{name}\nID: <code>{user['id']}</code>{'  🚫 đang chặn' if user['blocked'] else ''}\nĐơn: {info['orders']} · đang mở {info['open']} · "
            f"xong {info['done']}\nĐã trả: {money(info['paid'])}",
            [[InlineKeyboardButton(self.line(o), callback_data=f"A:v:{o.id}")] for o in self.store.of_user(user["id"])],
        )

    async def cmd_block(self, update, ctx):
        block, user = "unblock" not in update.message.text.split()[0].lower(), self.store.find_user(argument(update))
        if not user:
            return await self.show(update, "Không thấy khách này. Ví dụ: <code>/admin_block 123456789</code>")
        if user["id"] in self.cfg.admins:
            return await self.show(update, "Không chặn được admin.")
        self.store.block(user["id"], block)
        await self.show(update, f"{'🚫 Đã chặn' if block else '✅ Đã bỏ chặn'} {escape(user['name'] or str(user['id']))}.")

    async def cmd_broadcast(self, update, ctx):
        text = argument(update)
        if not text:
            return await self.show(update, "Gõ: <code>/admin_broadcast nội dung</code>. Bot cho xem lại trước khi gửi.")
        if len(text) > 3500:
            return await self.show(update, "Nội dung dài quá, tối đa 3.500 ký tự.")
        ctx.user_data["cast"] = text
        await self.show(
            update,
            f"Gửi cho <b>{self.store.audience()}</b> khách:\n\n{escape(text)}",
            [[InlineKeyboardButton("📣 Gửi", callback_data="A:cast:yes"), InlineKeyboardButton("Thôi", callback_data="A:cast:no")]],
        )

    async def do_broadcast(self, update, ctx, answer):
        text = ctx.user_data.pop("cast", None)
        await update.callback_query.answer()
        if answer != "yes" or not text:
            return await self.show(update, "Không gửi." if answer != "yes" else "Nội dung này đã gửi hoặc đã cũ. Gõ lại lệnh nếu cần.")
        count = self.store.broadcast(text)
        self.wake.set()
        await self.show(update, f"Đang gửi cho {count} khách.")

    async def cmd_export(self, update, ctx):
        out = io.StringIO()
        table = csv.writer(out)
        table.writerow(["Đơn", "Ngày", "Trạng thái", "Nền tảng, dạng", "Link", "Giá", "Đã trả", "ID khách", "Tên khách", "Username"])
        for o in self.store.recent(100_000):
            user = self.store.user(o.user_id)
            day = time.strftime("%Y-%m-%d %H:%M", time.gmtime(o.created + 7 * 3600))
            table.writerow(
                [
                    cell(v)
                    for v in (
                        o.id,
                        day,
                        self.state(o).split(" ", 1)[1],
                        self.name(o).split(" ", 1)[1],
                        o.link,
                        o.amount,
                        o.paid,
                        o.user_id,
                        user["name"],
                        user["username"],
                    )
                ]
            )
        await update.effective_chat.send_document(out.getvalue().encode("utf-8-sig"), filename="don-hang.csv")

    async def cmd_ping(self, update, ctx):
        s, up = self.store.stats(), int(time.time() - self.started)
        await self.show(
            update,
            f"✅ Bot đang chạy\nĐã chạy: {up // DAY} ngày {up % DAY // 3600} giờ {up % 3600 // 60} phút\nThông báo chờ gửi: {s['waiting']}\n"
            f"Dạng có giá: {len(self.store.prices())}\nTiền vào tự báo: {'có' if self.receiver else 'chưa nối, admin xác nhận tay'}"
            + ("\n🧪 Đang ở chế độ thử" if self.cfg.test else ""),
        )
