"""Các lệnh gõ tay của khách và admin."""

from __future__ import annotations

import time
from html import escape

from telegram import BotCommand, InlineKeyboardButton
from telegram.ext import CommandHandler

from .catalog import money, platform_name
from .lang import MORE
from .store import DAY
from .tap import answer
from .texts import t

USER_MENU = [
    ("start", "Gửi link cần gỡ"),
    ("don", "Đơn của tôi"),
    ("huongdan", "Cách dùng"),
    ("chinhsach", "Hoàn tiền, bảo hành, dữ liệu"),
    ("lienhe", "Nhắn admin"),
    ("ngonngu", "Ngôn ngữ / Language"),
]
USER_MENU_EN = [
    ("start", "Send a link to remove"),
    ("orders", "My orders"),
    ("guide", "How it works"),
    ("policy", "Refunds, warranty, data"),
    ("contact", "Message the admin"),
    ("language", "Language / Ngôn ngữ"),
]
MENUS = {"vi": USER_MENU, "en": USER_MENU_EN} | {
    code: [(name, text) for (name, _), text in zip(USER_MENU_EN, words.MENU, strict=True)] for code, words in MORE.items()
}
ADMIN_MENU = [
    ("baogia", "Admin: đơn chờ chốt"),
    ("viec", "Admin: đang làm"),
    ("gia", "Admin: giá gợi ý"),
    ("stats", "Admin: thống kê"),
    ("search", "Admin: tìm đơn"),
    ("admin", "Admin: bảng quản trị"),
    ("login", "Admin: đăng nhập web admin"),
]
ADMIN_HELP = """<b>Lệnh admin</b>
/admin bảng quản trị
/baogia đơn chờ báo giá, chờ khách trả lời
/viec đơn đang làm, chờ xác nhận tiền, cần hoàn tiền
/gia giá gợi ý khi báo giá
/stats thống kê đơn và tiền
/login đăng nhập web admin
/search số đơn, link hoặc tên khách
/admin_user ID hoặc @username: xem một khách
/admin_block ID: chặn khách
/admin_unblock ID: bỏ chặn
/admin_broadcast nội dung: gửi thông báo cho mọi khách
/admin_ping kiểm tra bot
Gõ <code>1001</code> hoặc <code>#1001</code> để mở đơn 1001. Trả lời thẳng vào thẻ đơn là nhắn cho khách của đơn đó."""


PERIODS = {"today": "Hôm nay", "week": "7 ngày", "month": "Tháng này", "all": "Tất cả"}


def period(name, now=None):
    """(tên kỳ, bắt đầu từ lúc nào), theo ngày của giờ Việt Nam."""
    now = now or time.time()
    midnight = (now + 7 * 3600) // DAY * DAY - 7 * 3600
    day = time.gmtime(now + 7 * 3600)
    return {
        "today": (time.strftime("Hôm nay, %d/%m/%Y", day), midnight),
        "week": ("7 ngày qua", midnight - 6 * DAY),
        "month": (time.strftime("Tháng %m/%Y", day), midnight - (day.tm_mday - 1) * DAY),
        "all": ("Từ trước tới nay", 0),
    }[name]


def menu(items):
    return [BotCommand(name, text) for name, text in items]


def argument(update):
    """Phần chữ sau tên lệnh, giữ nguyên xuống dòng."""
    parts = (update.message.text or "").split(maxsplit=1)
    return parts[1].strip() if len(parts) > 1 else ""


class Commands:
    def add_commands(self, app, private, admin):
        for names, action in (
            (["help", "huongdan", "guide"], self.cmd_guide),
            ("menu", self.cmd_start),
            ("profile", self.cmd_profile),
            ("search", self.cmd_search),
            (["support", "lienhe", "contact", "paysupport", "feedback"], self.cmd_support),
            (["chinhsach", "policy", "terms"], self.cmd_policy),
            (["cancel", "huy"], self.cmd_cancel),
        ):
            app.add_handler(CommandHandler(names, action, private))
        for name, action in (
            ("stats", self.cmd_stats),
            ("admin_user", self.cmd_user),
            ("admin_block", self.cmd_block),
            ("admin_unblock", self.cmd_block),
            ("admin_broadcast", self.cmd_broadcast),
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
            [
                [InlineKeyboardButton(self.line(o, None if admin else lang), callback_data=("A:v:" if admin else "o:") + str(o.id))]
                for o in orders
            ]
            + ([] if orders else self.home_row(lang)),
        )

    async def cmd_support(self, update, ctx):
        lang = self.lang(update)
        buttons = [self.contact(lang)] if self.cfg.support else []
        if self.cfg.website:
            buttons.append([InlineKeyboardButton(t(lang, "site_btn"), url=self.cfg.website)])
        await self.show(update, t(lang, "support_text"), buttons + self.home_row(lang))

    async def cmd_policy(self, update, ctx, oid=""):
        lang = self.lang(update)
        last = [[InlineKeyboardButton(t(lang, "back"), callback_data="o:" + oid)]] if oid.isdigit() else self.home_row(lang)
        await self.show(update, t(lang, "policy"), [[InlineKeyboardButton(t(lang, "wipe_btn"), callback_data="w")], *last])

    async def cmd_cancel(self, update, ctx):
        """Admin: bỏ bước đang gõ. Khách gõ /huy thường là muốn huỷ đơn, nên chỉ luôn chỗ huỷ."""
        ctx.user_data.clear()
        lang = self.lang(update)
        if self.is_admin(update):
            return await self.home(update, ctx, lang)
        orders = self.store.open_of(update.effective_user.id)
        await self.show(
            update,
            t(lang, "cancel_how" if orders else "cancel_none"),
            [[InlineKeyboardButton(self.line(o, lang), callback_data=f"o:{o.id}")] for o in orders[:8]]
            + [[*self.contact(lang), *self.home_row(lang)[0]]],
        )

    # ----- admin

    async def cmd_stats(self, update, ctx, name="month"):
        name = name if name in PERIODS else "month"
        title, since = period(name)
        r = self.store.report(since)
        rate = f" ({r['closed'] / r['links']:.0%} số link)" if 0 < r["closed"] <= r["links"] else ""
        lines = [
            f"📊 <b>{title}</b>\n",
            f"🔗 Link nhận: <b>{r['links']}</b>",
            f"🤝 Đã chốt: <b>{r['closed']}</b>{rate}",
            f"✅ Hoàn thành: <b>{r['done']}</b>",
            f"❌ Không làm được: <b>{r['failed']}</b>",
            f"🔧 Đang làm lúc này: <b>{r['doing']}</b>\n",
            f"💰 Tiền vào: <b>{money(r['money'])}</b>",
            f"↩️ Đã hoàn: <b>{money(r['back'])}</b>",
            f"💵 Còn lại: <b>{'-' if r['back'] > r['money'] else ''}{money(abs(r['money'] - r['back']))}</b>",
        ]
        if r["top"]:
            lines.append("\nNhiều nhất: " + " · ".join(f"{platform_name(p) if p != 'other' else 'Trang khác'} {n}" for p, n in r["top"]))
        if r["ratings"]:
            lines.append(f"⭐ Đánh giá: {r['stars']:.1f}/5 ({r['ratings']} lượt)".replace(".", ","))
        keys = [InlineKeyboardButton(("• " if k == name else "") + label, callback_data=f"A:stats:{k}") for k, label in PERIODS.items()]
        await self.show(update, "\n".join(lines), [keys[:2], keys[2:], [InlineKeyboardButton("⚙️ Quản trị", callback_data="A:home")]])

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
        self.store.wrote(update.effective_user.id, f"{'chặn' if block else 'bỏ chặn'} khách {user['id']}")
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

    async def do_broadcast(self, update, ctx, said):
        text = ctx.user_data.pop("cast", None)
        await answer(update.callback_query)
        if said != "yes" or not text:
            return await self.show(update, "Không gửi." if said != "yes" else "Nội dung này đã gửi hoặc đã cũ. Gõ lại lệnh nếu cần.")
        count = self.store.broadcast(text)
        self.store.wrote(update.effective_user.id, f"gửi thông báo cho {count} khách: {text[:80]}")
        self.wake.set()
        await self.show(update, f"Đang gửi cho {count} khách.")

    async def cmd_ping(self, update, ctx):
        s, up = self.store.stats(), int(time.time() - self.started)
        await self.show(
            update,
            f"✅ Bot đang chạy\nĐã chạy: {up // DAY} ngày {up % DAY // 3600} giờ {up % 3600 // 60} phút\nThông báo chờ gửi: {s['waiting']}\n"
            f"Giá gợi ý: {len(self.store.prices())}\nTiền vào tự báo: {'có' if self.cfg.bank and self.cfg.auto else 'chưa nối, admin xác nhận tay'}"
            + ("\n🧪 Đang ở chế độ thử" if self.cfg.test else ""),
        )
