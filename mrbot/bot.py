"""Màn hình Telegram cho khách và admin."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from html import escape

import httpx
from telegram import BotCommandScopeChat, InlineKeyboardButton, InlineKeyboardMarkup, LinkPreviewOptions, ReplyKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.error import BadRequest, Forbidden, RetryAfter, TelegramError
from telegram.ext import (
    Application,
    ApplicationHandlerStop,
    CallbackQueryHandler,
    CommandHandler,
    Defaults,
    MessageHandler,
    TypeHandler,
    filters,
)

from .catalog import PLATFORMS, money, parse_price, parse_table, platform_label, platform_name, type_name
from .commands import ADMIN_MENU, USER_MENU, USER_MENU_EN, Commands, menu
from .links import find_links
from .opener import identify
from .payments import Receiver, pay_code, qr_png, usdt_amount
from .store import DOING, DONE, DRAFT, NEW, REFUND, UNPAID, WAIT, Store
from .texts import ABOUT, ICON, INTRO, LANGS, T, eta, state, t

log = logging.getLogger(__name__)
A_TODO, A_ALL, A_PRICE = "🛠 Đơn cần làm", "📋 Tất cả đơn", "💰 Bảng giá"
CONFIRM = {"got": "Xác nhận đã nhận đủ tiền", "no": "Không làm được, hoàn tiền", "back": "Đã chuyển tiền hoàn cho khách", "done": "Đã xong"}
PAGE = 8


def rows(buttons, width=1):
    return [buttons[i : i + width] for i in range(0, len(buttons), width)]


def btn(text, data):
    return InlineKeyboardButton(text, callback_data=data)


def vn_time(stamp):
    return time.strftime("%H:%M %d/%m/%Y", time.gmtime(stamp + 7 * 3600))


class Bot(Commands):
    def __init__(self, cfg, store: Store, web: httpx.AsyncClient | None = None):
        self.cfg, self.store, self.web = cfg, store, web
        self.wake, self.receiver, self.sender = asyncio.Event(), None, None
        self.started = time.time()

    # ----- khởi động

    def build(self, builder=None):
        app = (
            (builder or Application.builder())
            .token(self.cfg.token)
            .concurrent_updates(16)
            .defaults(Defaults(parse_mode=ParseMode.HTML, link_preview_options=LinkPreviewOptions(is_disabled=True)))
            .post_init(self.start)
            .post_stop(self.stop)
            .build()
        )
        app.add_handler(TypeHandler(Update, self.gate), group=-1)
        private, admin = filters.ChatType.PRIVATE, filters.User(self.cfg.admins)
        app.add_handler(CommandHandler("start", self.cmd_start, private))
        app.add_handler(CommandHandler(["don", "orders"], self.cmd_mine, private))
        app.add_handler(CommandHandler(["ngonngu", "language"], self.cmd_lang, private))
        app.add_handler(CommandHandler("admin", self.cmd_admin, private & admin))
        app.add_handler(CommandHandler("viec", self.cmd_todo, private & admin))
        app.add_handler(CommandHandler("gia", self.cmd_price, private & admin))
        self.add_commands(app, private, admin)
        app.add_handler(
            MessageHandler(private & filters.UpdateType.MESSAGE & (filters.TEXT | filters.CAPTION) & ~filters.COMMAND, self.on_text)
        )
        app.add_handler(MessageHandler(private & filters.UpdateType.MESSAGE, self.cmd_help))
        app.add_handler(CallbackQueryHandler(self.on_button))
        app.add_error_handler(self.on_error)
        self.app = app
        return app

    async def start(self, app):
        self.web = self.web or httpx.AsyncClient(timeout=8)
        loop = asyncio.get_running_loop()
        if self.cfg.bank and self.cfg.auto:
            self.receiver = Receiver(self.cfg, self.store, lambda: loop.call_soon_threadsafe(self.wake.set))
        await app.bot.set_my_commands(menu(USER_MENU))
        await app.bot.set_my_commands(menu(USER_MENU_EN), language_code="en")
        try:
            for code in ABOUT:
                await app.bot.set_my_short_description(ABOUT[code], language_code=code or None)
                await app.bot.set_my_description(INTRO[code], language_code=code or None)
        except TelegramError as exc:  # chỉ là lời giới thiệu, không được làm bot dừng
            log.warning("chưa cập nhật được lời giới thiệu: %s", exc)
        for admin in self.cfg.admins:
            try:
                await app.bot.set_my_commands(menu(ADMIN_MENU + USER_MENU), scope=BotCommandScopeChat(admin))
            except BadRequest:
                log.warning("admin %s chưa bấm /start với bot", admin)
        self.sender = asyncio.create_task(self.send_loop())

    async def stop(self, app):
        if self.receiver:
            await asyncio.to_thread(self.receiver.stop)
        if self.sender:
            self.sender.cancel()
            await asyncio.gather(self.sender, return_exceptions=True)
        await self.web.aclose()

    async def on_error(self, update, ctx):
        log.error("lỗi khi xử lý tin nhắn", exc_info=ctx.error)
        if isinstance(update, Update) and update.effective_chat:
            try:
                await ctx.bot.send_message(update.effective_chat.id, t(self.lang(update), "error"))
            except TelegramError:
                pass

    async def gate(self, update, ctx):
        """Chạy trước mọi lệnh: chặn khách bị khoá, và khi đang thử thì chỉ cho admin vào."""
        user = update.effective_user
        if user is None or (not self.is_admin(update) and self.store.is_blocked(user.id)):
            raise ApplicationHandlerStop
        if update.message and (update.message.text or "").startswith("/"):
            ctx.user_data.pop("typing", None)  # gõ lệnh khác là bỏ bước đang nhập dở
        if self.cfg.test and not self.is_admin(update):
            if update.effective_message and update.effective_chat.type == "private":
                await update.effective_chat.send_message(
                    "Bot đang chạy thử, bạn quay lại sau nhé.\nThis bot is being tested. Please come back later."
                )
            raise ApplicationHandlerStop

    # ----- tiện ích

    def is_admin(self, update):
        return update.effective_user.id in self.cfg.admins

    def lang(self, update):
        user = update.effective_user
        lang = self.store.seen(user.id, user.full_name, user.username)
        if not lang:  # chưa chọn ngôn ngữ mà đã gửi link: vẫn lưu tên để admin biết là ai
            self.store.set_lang(user.id, "vi", user.full_name, user.username)
        return lang or "vi"

    async def show(self, update, text, buttons=(), photo=None):
        """Gửi màn hình. Bấm nút thì thay màn hình cũ, gõ chữ thì gửi tin mới."""
        markup, query, chat = InlineKeyboardMarkup(buttons) if buttons else None, update.callback_query, update.effective_chat
        old = query.message if query else None
        if old and not photo and getattr(old, "text", None):
            try:
                return await query.edit_message_text(text, reply_markup=markup)
            except BadRequest as exc:
                if "not modified" in str(exc).lower():
                    return
        if photo:
            await chat.send_photo(photo, caption=text, reply_markup=markup)
        else:
            await chat.send_message(text, reply_markup=markup)
        if old:
            try:
                await chat.delete_message(old.message_id)
            except TelegramError:
                pass

    def name(self, order, lang="vi"):
        return f"{platform_label(order.platform, lang)} · {type_name(order.platform, order.key, lang) if order.key else '?'}"

    def keyboard(self, update, lang):
        keys = [[t(lang, "send"), t(lang, "mine")], [t(lang, "lang")]]
        if self.is_admin(update):
            keys = [[A_TODO, A_ALL], [A_PRICE], *keys]
        return ReplyKeyboardMarkup(keys, resize_keyboard=True, is_persistent=True)

    # ----- khách: lệnh và menu

    async def cmd_start(self, update, ctx):
        ctx.user_data.clear()
        user = update.effective_user
        lang = self.store.seen(user.id, user.full_name, user.username)
        if not lang:
            return await self.ask_lang(update)
        await self.welcome(update, ctx, lang)

    async def welcome(self, update, ctx, lang):
        await update.effective_chat.send_message(
            t(lang, "hello", name=escape(update.effective_user.first_name or "")), reply_markup=self.keyboard(update, lang)
        )
        await self.home(update, ctx, lang)

    async def ask_lang(self, update):
        await self.show(update, "Chọn ngôn ngữ / Choose your language", [[btn(name, "l:" + code) for code, name in LANGS.items()]])

    async def cmd_lang(self, update, ctx):
        await self.ask_lang(update)

    async def cmd_help(self, update, ctx):
        await self.say(update, self.lang(update), "no_link")

    async def say(self, update, lang, key, **values):
        """Câu báo ngắn, luôn kèm lối về trang chính và lối hỏi admin."""
        row = [btn(t(lang, "home_btn"), "h")]
        if self.cfg.support:
            row.append(self.contact(lang))
        await self.show(update, t(lang, key, **values), [row])

    def contact(self, lang):
        return InlineKeyboardButton(t(lang, "contact_btn"), url="https://t.me/" + self.cfg.support.lstrip("@"))

    def pages(self, base, page, more):
        row = [btn("‹", f"{base}:{page - 1}")] if page else []
        return [row + ([btn("›", f"{base}:{page + 1}")] if more else [])] if page or more else []

    async def home(self, update, ctx, lang):
        ctx.user_data.pop("chosen", None)
        ctx.user_data.pop("typing", None)
        open_ = {p for p, _ in self.store.prices()}
        buttons = [btn(platform_label(p, lang), "p:" + p) for p in PLATFORMS if p in open_]
        await self.show(update, t(lang, "home" if buttons else "closed"), rows(buttons, 2))

    async def cmd_mine(self, update, ctx, page=0):
        lang = self.lang(update)
        orders = self.store.of_user(update.effective_user.id, PAGE + 1, page * PAGE)
        await self.show(
            update,
            t(lang, "list" if orders else "none"),
            [[btn(self.line(o, lang), f"o:{o.id}")] for o in orders[:PAGE]]
            + self.pages("ol", page, len(orders) > PAGE)
            + [[btn(t(lang, "home_btn"), "h")]],
        )

    def line(self, order, lang="vi"):
        return f"#{order.id} · {self.name(order, lang)} · {self.state(order, lang)}"

    def state(self, order, lang="vi"):
        if order.claimed and order.state in UNPAID:
            return "🔍 " + t(lang, "claimed")
        return f"{ICON[order.state]} {state(lang, order.state)}"

    # ----- khách: nhận link

    async def on_text(self, update, ctx):
        text = (update.message.text or update.message.caption or "").strip()
        lang = self.lang(update)
        menu = {T["send"]: self.home, T["mine"]: self.cmd_mine, T["lang"]: self.cmd_lang}
        for names, action in menu.items():
            if text in names:
                ctx.user_data.pop("typing", None)
                return await (action(update, ctx, lang) if action == self.home else action(update, ctx))
        if ctx.user_data.get("typing") == "feedback":
            return await self.send_feedback(update, ctx, text)
        if self.is_admin(update):
            admin = {A_TODO: self.cmd_todo, A_ALL: self.admin_all, A_PRICE: self.cmd_price}.get(text)
            if admin:
                ctx.user_data.pop("typing", None)
                return await admin(update, ctx)
            if ctx.user_data.get("typing"):
                return await self.save_price(update, ctx, text)
            if text.startswith("#") and text[1:].isascii() and text[1:].isdigit() and len(text) < 12:
                return await self.admin_order(update, int(text[1:]))
        await self.on_link(update, ctx, text, lang)

    async def on_link(self, update, ctx, text, lang):
        uid, found_links = update.effective_user.id, find_links(text)
        if not found_links:
            order = self.store.refund_to(uid, text) if len(text) >= 6 else None
            self.wake.set()
            return await (self.say(update, lang, "refund_saved", id=order.id) if order else self.say(update, lang, "no_link"))
        if len(found_links) > 1:
            return await self.say(update, lang, "one")
        await update.effective_chat.send_action("typing")
        found = await identify(text, self.web)
        if not found:
            return await self.say(update, lang, "no_link")
        if found.bad:
            return await self.say(update, lang, "general" if found.bad == "general" else "unpriced")
        if not found.platform:
            return await self.say(update, lang, "short")
        prices = self.store.prices()
        # Bỏ dạng chưa có giá; còn lại dạng nào khách chỉ được chọn trong các dạng hợp với link.
        found.may = [k for k in found.may if (found.platform, k) in prices]
        if not found.may:
            return await self.say(update, lang, "unpriced")
        order, existed = self.store.add(uid, found)
        if not order:
            return await self.say(update, lang, "many")
        if existed:
            return await self.pay(update, order, lang, note=t(lang, "exists"))
        chosen, note = ctx.user_data.pop("chosen", None), ""
        fits = chosen and chosen[0] == order.platform and chosen[1] in order.may
        if len(order.may) > 1 and not fits:
            return await self.pick_type(update, order, lang)
        key = chosen[1] if fits else order.may[0]
        if chosen and not fits:
            note = t(
                lang,
                "differs",
                real=f"{platform_name(order.platform, lang)} · {type_name(order.platform, key, lang)}",
                chosen=f"{platform_name(chosen[0], lang)} · {type_name(*chosen, lang)}",
            )
        order = self.store.pick(order.id, uid, key)
        await (self.pay(update, order, lang, note=note) if order else self.show(update, t(lang, "error")))

    async def pick_type(self, update, order, lang):
        prices = self.store.prices()
        await self.show(
            update,
            t(lang, "which", platform=platform_name(order.platform, lang)) + "\n\n🔗 " + escape(order.link[:300]),
            [
                [btn(f"{type_name(order.platform, k, lang)} · {money(prices[order.platform, k][0])}", f"k:{order.id}:{k}")]
                for k in order.may
                if (order.platform, k) in prices
            ]
            + [[btn(t(lang, "home_btn"), "h")]],
        )

    async def pay(self, update, order, lang, how="", note=""):
        """Màn hình một đơn: giá, trạng thái, và cách trả tiền nếu chưa trả đủ."""
        if order.state == DRAFT:
            return await self.pick_type(update, order, lang)
        link = order.link if len(order.link) <= 200 else order.link[:200] + "…"
        text = (note + "\n\n" if note else "") + t(
            lang,
            "order",
            id=order.id,
            name=self.name(order, lang),
            link=escape(link),
            price=money(order.amount),
            eta=t(lang, "eta", eta=escape(eta(lang, order.eta))) if order.eta else "",
        )
        unpaid = order.state in UNPAID
        if unpaid and order.paid:
            text += t(lang, "paid_part", paid=money(order.paid), left=money(order.left))
        if not unpaid or order.claimed:
            marks = {NEW: ("✅", "▫️", "▫️"), DOING: ("✅", "🔧", "▫️"), DONE: ("✅", "✅", "✅")}.get(order.state)
            steps = t(lang, "steps", a=marks[0], b=marks[1], c=marks[2]) if marks else ""
            row = [btn(t(lang, "mine"), "ol:0"), btn(t(lang, "home_btn"), "h")]
            return await self.show(
                update,
                text + steps + t(lang, "state", state=self.state(order, lang)),
                [row] + ([[self.contact(lang)]] if self.cfg.support else []),
            )
        cfg, buttons, photo = self.cfg, [], None
        ways = [w for w, on in (("bank", cfg.bank), ("usdt", cfg.usdt)) if on]
        how = how if how in ways else ways[0] if len(ways) == 1 else ""
        if how == "bank":
            code = pay_code(order.id)
            text += t(
                lang,
                "bank",
                bank=escape(cfg.bank_name),
                no=escape(cfg.account_no),
                owner=escape(cfg.account_name),
                left=money(order.left),
                code=code,
            )
            text += t(lang, "auto") if cfg.auto else ""
            photo = await asyncio.to_thread(qr_png, cfg, code, order.left)
        elif how == "usdt":
            text += t(
                lang,
                "usdt",
                network=escape(cfg.usdt_network),
                address=escape(cfg.usdt_address),
                usdt=usdt_amount(order.left, cfg.usdt_rate, order.id),
            )
        else:
            text += t(lang, "how")
            buttons += [[btn(t(lang, w + "_btn"), f"m:{order.id}:{w}")] for w in ways]
        if how == "usdt" or (how == "bank" and not cfg.auto):
            buttons.append([btn(t(lang, "claim_btn"), f"c:{order.id}:{how}:{order.left}")])
        if self.cfg.test:
            text = "🧪 <b>CHẾ ĐỘ THỬ, KHÔNG CHUYỂN TIỀN</b>\n\n" + text
            buttons.append([btn("🧪 Giả lập tiền vào đủ", f"T:{order.id}:{order.left}")])
        if how and len(ways) > 1:
            buttons.append([btn(t(lang, "method_btn"), f"o:{order.id}")])
        if order.state == WAIT and not order.paid and len(order.may) > 1:
            buttons.append([btn(t(lang, "retype_btn"), f"r:{order.id}")])
        if order.paid:
            buttons.append([btn(t(lang, "stop_btn"), f"x:{order.id}")])
        last = [btn(t(lang, "drop_btn"), f"d:{order.id}")] if order.state == WAIT and not order.paid else []
        buttons.append([*last, btn(t(lang, "home_btn"), "h")])
        await self.show(update, text, buttons, photo)

    # ----- mọi nút bấm

    async def on_button(self, update, ctx):
        query, uid = update.callback_query, update.effective_user.id
        lang, (act, *arg) = self.lang(update), (query.data or "").split(":")
        if query.message is None or query.message.chat.type != "private":
            return await query.answer()
        if act == "A":
            if not self.is_admin(update):
                return await query.answer()
            return await self.on_admin(update, ctx, *arg)

        async def stale():
            await query.answer(t(lang, "old"), show_alert=True)

        if act == "l" and arg[0] in LANGS:
            await query.answer()
            self.store.set_lang(uid, arg[0], update.effective_user.full_name, update.effective_user.username)
            return await self.welcome(update, ctx, arg[0])
        if act in ("h", "p", "t"):
            await query.answer()
            return await self.browse(update, ctx, lang, act, arg)
        if act == "ol" and arg and arg[0].isdigit():
            await query.answer()
            return await self.cmd_mine(update, ctx, int(arg[0]))
        order = self.store.order(int(arg[0]), uid) if arg and arg[0].isdigit() else None
        if not order:
            return await stale()
        if act == "k":
            new = self.store.pick(order.id, uid, arg[1])
            if not new:
                return await stale()
            await query.answer()
            return await self.pay(update, new, lang)
        if act == "r":
            if order.state not in (DRAFT, WAIT) or order.paid or order.claimed:
                return await stale()
            await query.answer()
            return await self.pick_type(update, order, lang)
        if act in ("o", "m"):
            await query.answer()
            return await self.pay(update, order, lang, how=arg[1] if act == "m" else "")
        if act == "c":  # số tiền trên màn hình phải còn đúng
            new = self.store.claim(order.id, uid, arg[1]) if str(order.left) == arg[2] else None
            if not new:
                return await stale()
            await query.answer()
            self.wake.set()
            return await self.pay(update, new, lang)
        if act == "T" and self.cfg.test:
            ok = str(order.left) == arg[1] and self.store.confirm_money(order.id, order.left, uid)
            if not ok:
                return await stale()
            await query.answer()
            self.wake.set()
            return await self.pay(update, self.store.order(order.id), lang)
        if act == "d":
            new = self.store.drop(order.id, uid)
            if not new:
                return await stale()
            await query.answer()
            return await self.pay(update, new, lang)
        if act == "x":
            if order.state not in UNPAID or not order.paid:
                return await stale()
            await query.answer()
            return await self.show(
                update,
                t(lang, "sure_stop", id=order.id, paid=money(order.paid)),
                [[btn(t(lang, "yes_stop"), f"xx:{order.id}")], [btn(t(lang, "back"), f"o:{order.id}")]],
            )
        if act == "xx":
            new = self.store.cancel(order.id, uid)
            if not new:
                return await stale()
            await query.answer()
            self.wake.set()
            return await self.pay(update, new, lang)
        await stale()

    async def browse(self, update, ctx, lang, act, arg):
        prices = self.store.prices()
        ctx.user_data.pop("typing", None)
        if act == "t" and tuple(arg) in prices:
            platform, key = arg
            ctx.user_data["chosen"] = (platform, key)
            amount, time_ = prices[platform, key]
            return await self.show(
                update,
                t(
                    lang,
                    "ask_link",
                    name=f"{platform_label(platform, lang)} · {type_name(platform, key, lang)}",
                    price=money(amount),
                    eta=t(lang, "eta", eta=escape(eta(lang, time_))) if time_ else "",
                ),
                [[btn(t(lang, "back"), "p:" + platform)]],
            )
        ctx.user_data.pop("chosen", None)
        if act != "h" and arg and any(p == arg[0] for p, _ in prices):
            platform = arg[0]
            buttons = [
                [btn(f"{type_name(platform, k, lang)} · {money(prices[platform, k][0])}", f"t:{platform}:{k}")]
                for k, *_ in PLATFORMS[platform][1]
                if (platform, k) in prices
            ]
            return await self.show(
                update, t(lang, "choose", platform=platform_label(platform, lang)), [*buttons, [btn(t(lang, "back"), "h")]]
            )
        await self.home(update, ctx, lang)

    # ----- admin

    async def cmd_admin(self, update, ctx):
        s = self.store.stats()
        await self.show(
            update,
            f"⚙️ <b>Quản trị</b>{' · 🧪 chế độ thử' if self.cfg.test else ''}\n\n🛠 Cần làm: <b>{s['todo']}</b> đơn\n💰 Hôm nay: <b>{money(s['today'])}</b>\n"
            f"👥 Khách: {s['users']}\n\nGõ <code>#số đơn</code> để mở nhanh một đơn.",
            [
                [btn(f"🛠 Đơn cần làm ({s['todo']})", "A:list:todo:0"), btn(A_ALL, "A:list:all:0")],
                [btn(A_PRICE, "A:prices"), btn("📊 Thống kê", "A:stats")],
                [btn("❔ Danh sách lệnh", "A:help"), btn("🔄 Làm mới", "A:home")],
            ],
        )

    async def cmd_todo(self, update, ctx):
        await self.admin_list(update, "todo")

    async def admin_all(self, update, ctx):
        await self.admin_list(update, "all")

    async def admin_list(self, update, kind, page=0):
        orders = (self.store.todo if kind == "todo" else self.store.recent)(PAGE + 1, page * PAGE)
        title = "🛠 <b>Đơn cần làm</b>, cũ nhất ở trên" if kind == "todo" else "📋 <b>Tất cả đơn</b>, mới nhất ở trên"
        await self.show(
            update,
            title if orders else title + "\n\nKhông có đơn nào.",
            [[btn(self.line(o), f"A:v:{o.id}")] for o in orders[:PAGE]]
            + self.pages("A:list:" + kind, page, len(orders) > PAGE)
            + [[btn("⚙️ Quản trị", "A:home")]],
        )

    def card(self, order, title=""):
        user = self.store.user(order.user_id)
        who = f'<a href="tg://user?id={order.user_id}">{escape(user["name"][:60] or "Khách")}</a>' + (
            f" @{escape(user['username'])}" if user["username"] else ""
        )
        lines = [f"<b>{title}</b>\n"] if title else []
        lines += [
            f"🧾 <b>Đơn #{order.id}</b> · {self.state(order)}\n",
            self.name(order),
            f"🔗 {escape(order.link)}",
            f"👤 {who} · <code>{order.user_id}</code>",
            f"💰 Giá: {money(order.amount)} · Đã trả: {money(order.paid)}",
            f"🕐 {vn_time(order.created)}",
        ]
        if order.paid > order.amount:
            lines.append(f"⚠️ Khách trả dư {money(order.paid - order.amount)}.")
        if not order.sure:
            lines.append(f"⚠️ Bot chưa chắc dạng này{': ' + escape(order.note) if order.note else ''}. Kiểm tra link trước khi nhận.")
        if order.claimed and order.state in UNPAID:
            if order.claimed == "usdt" and self.cfg.usdt:
                lines.append(
                    f"Khách báo đã chuyển <b>{usdt_amount(order.left, self.cfg.usdt_rate, order.id)} USDT</b> ({escape(self.cfg.usdt_network)})."
                )
            else:
                lines.append(f"Khách báo đã chuyển khoản <b>{money(order.left)}</b>, nội dung <code>{pay_code(order.id)}</code>.")
        if order.state == REFUND:
            lines.append(
                f"Cần hoàn: <b>{money(order.paid)}</b>\nNơi nhận: {escape(order.refund_to) if order.refund_to else 'khách chưa gửi'}"
            )
        i = order.id
        if order.state in UNPAID:
            buttons = [[btn("✅ Đã nhận đủ tiền", f"A:ask:got:{i}:{order.left}")]] + (
                [[btn("❌ Chưa thấy tiền", f"A:unseen:{i}")]] if order.claimed else []
            )
        elif order.state in (NEW, DOING):
            buttons = [
                [btn("✅ Nhận đơn", f"A:take:{i}") if order.state == NEW else btn("🎉 Xong", f"A:ask:done:{i}")],
                [btn("✏️ Sai dạng", f"A:wrong:{i}"), btn("🚫 Không làm được", f"A:ask:no:{i}")],
            ]
        else:
            buttons = [[btn("💸 Đã hoàn tiền", f"A:ask:back:{i}")]] if order.state == REFUND else []
        return "\n".join(lines), [*buttons, [btn("‹ Đơn cần làm", "A:list:todo:0")]]

    async def admin_order(self, update, oid, title=""):
        order = self.store.order(oid)
        if not order or order.state == DRAFT:
            return await self.show(update, f"Không có đơn #{oid}.", [[btn("⚙️ Quản trị", "A:home")]])
        await self.show(update, *self.card(order, title))

    async def on_admin(self, update, ctx, act, *arg):
        query, who = update.callback_query, update.effective_user.id
        if act == "cast":
            return await self.do_broadcast(update, ctx, arg[0])
        if act in ("home", "list", "stats", "help"):
            await query.answer()
            ctx.user_data.pop("typing", None)
            if act == "list":
                return await self.admin_list(update, arg[0], int(arg[1]))
            return await {"home": self.cmd_admin, "stats": self.cmd_stats, "help": self.cmd_guide}[act](update, ctx)
        if act in ("prices", "pp", "pt", "table"):
            await query.answer()
            return await self.admin_price(update, ctx, act, arg)
        store = self.store
        oid = int(arg[1] if act == "ask" else arg[0])
        if not store.order(oid):  # nút từ một cơ sở dữ liệu cũ
            return await query.answer(f"Không có đơn #{oid}.", show_alert=True)
        if act == "ask":
            what, oid, *left = arg
            await query.answer()
            order = store.order(int(oid))
            detail = {
                "got": f"Số tiền: <b>{money(left[0])}</b>" if left else "",
                "no": f"Cần hoàn cho khách: <b>{money(order.paid)}</b>",
                "back": f"Số tiền đã hoàn: <b>{money(order.paid)}</b>",
                "done": "Khách sẽ được báo là đã gỡ xong.",
            }[what]
            return await self.show(
                update,
                f"<b>Đơn #{oid}</b>\n{CONFIRM[what]}?\n{detail}",
                [[btn("Đúng", ":".join(("A", what, oid, *left)))], [btn("‹ Quay lại", f"A:v:{oid}")]],
            )
        if act == "v":
            await query.answer()
            return await self.admin_order(update, oid)
        if act == "wrong":
            order, prices = store.order(oid), store.prices()
            if order.state not in (NEW, DOING):
                await query.answer("Đơn đã đổi trạng thái.", show_alert=True)
                return await self.admin_order(update, oid)
            await query.answer()
            higher = [
                (k, prices[order.platform, k][0])
                for k, *_ in PLATFORMS[order.platform][1]
                if k != order.key and (order.platform, k) in prices and prices[order.platform, k][0] > order.paid
            ]
            text = (
                "Link này đúng ra là dạng nào? Khách sẽ được báo trả thêm phần chênh."
                if higher
                else "Không có dạng nào giá cao hơn số khách đã trả."
            )
            return await self.show(
                update,
                f"<b>Đơn #{oid}</b> · {self.name(order)}\n{text}",
                [[btn(f"{type_name(order.platform, k)} · thêm {money(a - order.paid)}", f"A:set:{oid}:{k}")] for k, a in higher]
                + [[btn("‹ Quay lại", f"A:v:{oid}")]],
            )
        actions = {
            "take": lambda: store.take(oid, who),
            "done": lambda: store.finish(oid, who),
            "no": lambda: store.refuse(oid, who),
            "back": lambda: store.refunded(oid, who),
            "unseen": lambda: store.unclaim(oid, who),
            "set": lambda: store.retype(oid, arg[1], who),
            "got": lambda: store.confirm_money(oid, int(arg[1]), who),
        }
        ok = act in actions and actions[act]()
        await query.answer(None if ok else "Đơn đã đổi trạng thái.", show_alert=not ok)
        self.wake.set()
        await self.admin_order(update, oid)

    # ----- admin: bảng giá

    async def cmd_price(self, update, ctx):
        await self.admin_price(update, ctx, "prices", ())

    async def admin_price(self, update, ctx, act, arg, note=""):
        prices = self.store.prices()
        ctx.user_data.pop("typing", None)
        back = [btn("‹ Quay lại", "A:prices")]

        def cost(p, k):
            return money(prices[p, k][0]) + (f" · {prices[p, k][1]}" if prices[p, k][1] else "") if (p, k) in prices else "chưa nhận"

        if act == "pt":
            platform, key = arg
            ctx.user_data["typing"] = [platform, key]
            return await self.show(
                update,
                f"<b>{PLATFORMS[platform][0]} · {type_name(platform, key)}</b>\nĐang là: {escape(cost(platform, key))}\n\n"
                "Gửi giá mới, ví dụ:\n<code>500k</code>\n<code>1.500.000, 1-3 ngày</code>\nGửi <code>bỏ</code> để ngừng nhận dạng này.",
                [[btn("‹ Quay lại", "A:pp:" + platform)]],
            )
        if act == "pp":
            platform = arg[0]
            return await self.show(
                update,
                note + f"<b>{platform_label(platform)}</b>\nBấm vào dạng để sửa giá:",
                [[btn(f"{vi} · {cost(platform, k)}"[:64], f"A:pt:{platform}:{k}")] for k, vi, _ in PLATFORMS[platform][1]] + [back],
            )
        if act == "table":
            ctx.user_data["typing"] = "table"
            lines = []
            for p, (name, types) in PLATFORMS.items():
                lines += [name] + [f"- {vi}: " + (cost(p, k).replace(" · ", ", ") if (p, k) in prices else "") for k, vi, _ in types]
            return await self.show(
                update,
                "Chép bảng này, điền giá rồi gửi lại. Dòng để trống giữ nguyên như cũ.\n\n<pre>" + escape("\n".join(lines)) + "</pre>",
                [back],
            )
        total = sum(len(types) for _, types in PLATFORMS.values())
        buttons = [
            btn(f"{platform_label(p)} {sum((p, k) in prices for k, *_ in types)}/{len(types)}", "A:pp:" + p)
            for p, (_, types) in PLATFORMS.items()
        ]
        await self.show(
            update,
            note + f"💰 <b>Bảng giá</b>: {len(prices)}/{total} dạng đã có giá.\nDạng chưa có giá thì khách không thấy và không đặt được.",
            [*rows(buttons, 2), [btn("📝 Nhập cả bảng", "A:table"), btn("⚙️ Quản trị", "A:home")]],
        )

    async def save_price(self, update, ctx, text):
        typing = ctx.user_data["typing"]
        if typing == "table":
            table, wrong = parse_table(text)
            self.store.set_prices(table)
            note = f"Đã lưu {len(table)} giá.\n" + ("Dòng chưa hiểu:\n" + escape("\n".join(wrong)[:1500]) + "\n" if wrong else "") + "\n"
            return await self.admin_price(update, ctx, "prices", (), note)
        platform, key = typing
        try:
            price = parse_price(text)
        except ValueError:
            return await self.show(
                update, "Chưa hiểu giá này. Ví dụ: <code>500k</code> hoặc <code>1.500.000, 1-3 ngày</code> (thấp nhất 10.000đ)."
            )
        self.store.set_prices({(platform, key): price})
        await self.admin_price(update, ctx, "pp", (platform,), "Đã lưu.\n\n")

    # ----- gửi thông báo trong hàng chờ

    def notice(self, item):
        kind, data = item["kind"], item["data"]
        order = self.store.order(item["order_id"]) if item["order_id"] else None
        if kind == "admin_unknown":
            amount, content = json.loads(data)
            return (
                f"⚠️ Tiền vào <b>{money(amount)}</b> không khớp đơn nào.\nNội dung: {escape(content) or '(trống)'}\n\nTìm đúng đơn, gõ #số đơn rồi bấm “Đã nhận đủ tiền”.",
                [],
            )
        if kind == "broadcast":
            return escape(data), []
        if kind == "admin_feedback":
            uid, words = json.loads(data)
            user = self.store.user(uid)
            return (
                f'💬 Góp ý từ <a href="tg://user?id={uid}">{escape(user["name"] or "Khách")}</a> (<code>{uid}</code>):\n{escape(words)}',
                [],
            )
        if kind.startswith("admin_"):
            title = {
                "admin_new": f"🔔 ĐƠN MỚI, ĐÃ THANH TOÁN {money(order.paid)}",
                "admin_claim": "🔍 Khách báo đã trả tiền, cần kiểm tra",
                "admin_extra": f"⚠️ Tiền vào thêm {money(data or 0)} cho đơn này",
                "admin_refund": "💸 Khách cần hoàn tiền",
            }[kind]
            return self.card(order, title)
        lang = self.store.user(order.user_id)["lang"]
        text = t(
            lang,
            kind,
            id=order.id,
            name=self.name(order, lang),
            price=money(order.amount),
            paid=money(order.paid),
            left=money(order.left),
            data=money(data or 0),
        )
        unpaid = kind in ("user_more", "user_short", "user_not_seen")
        label = {"vi": "Trả tiền", "en": "Pay"} if unpaid else {"vi": "Xem đơn", "en": "View order"}
        buttons = [[btn(label[lang], f"o:{order.id}")]]
        if order.paid and order.state in UNPAID and unpaid:
            buttons.append([btn(t(lang, "stop_btn"), f"x:{order.id}")])
        return text, buttons

    async def flush(self):
        for item in self.store.notices():
            try:
                text, buttons = self.notice(item)
                await self.app.bot.send_message(item["chat_id"], text, reply_markup=InlineKeyboardMarkup(buttons) if buttons else None)
            except RetryAfter:
                self.store.notice_later(item["id"], 60)
            except (Forbidden, BadRequest) as exc:  # người nhận đã chặn bot hoặc chưa từng bấm /start
                log.error("không gửi được %s tới %s: %s", item["kind"], item["chat_id"], exc)
                # Admin mở bot muộn vẫn phải nhận được đơn, nên thử lại trong khoảng một ngày.
                if item["kind"].startswith("admin_") and item["tries"] < 150:
                    self.store.notice_later(item["id"], 600)
                else:
                    self.store.notice_done(item["id"])
            except TelegramError as exc:
                log.warning("tạm chưa gửi được thông báo: %s", type(exc).__name__)
                self.store.notice_later(item["id"], min(600, 10 * 2 ** min(item["tries"], 6)))
            else:
                self.store.notice_done(item["id"])

    async def send_loop(self):
        while True:
            self.wake.clear()
            try:
                await self.flush()
            except Exception:
                log.exception("lỗi khi gửi thông báo")
            try:
                await asyncio.wait_for(self.wake.wait(), 15)
            except asyncio.TimeoutError:
                pass
