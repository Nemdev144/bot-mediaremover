"""Màn hình Telegram cho khách và admin."""

from __future__ import annotations

import asyncio
import json
import logging
import re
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

from .care import CARE_KINDS, SAY, Care
from .catalog import FOREVER, PLATFORMS, money, parse_price, parse_table, platform_label, platform_name, type_name
from .commands import ADMIN_MENU, USER_MENU, USER_MENU_EN, Commands, menu
from .links import find_links
from .opener import identify
from .payments import Receiver, pay_code, qr_png, usdt_amount
from .store import CANCEL, DOING, DONE, DRAFT, NEW, REFUND, UNPAID, WAIT, Store
from .texts import ABOUT, ICON, INTRO, LANGS, T, due, eta, state, t, warranty, warranty_until

log = logging.getLogger(__name__)
POPULAR = ("facebook", "tiktok", "instagram", "youtube", "maps")
HOW_GROUPS = {"hold": ("telegram", "discord"), "bar": ("blogger", "wordpress", "website"), "serp": ("serp",)}
A_TODO, A_ALL, A_PRICE = "🛠 Đơn cần làm", "📋 Tất cả đơn", "💰 Bảng giá"
CONFIRM = {"got": "Xác nhận đã nhận đủ tiền", "no": "Không làm được, hoàn tiền", "back": "Đã chuyển tiền hoàn cho khách", "done": "Đã xong"}
PAGE = 8


def rows(buttons, width=1):
    return [buttons[i : i + width] for i in range(0, len(buttons), width)]


def btn(text, data):
    return InlineKeyboardButton(text, callback_data=data)


def vn_time(stamp):
    return time.strftime("%H:%M %d/%m/%Y", time.gmtime(stamp + 7 * 3600))


class Bot(Commands, Care):
    def __init__(self, cfg, store: Store, web: httpx.AsyncClient | None = None):
        self.cfg, self.store, self.web = cfg, store, web
        self.wake, self.receiver, self.sender = asyncio.Event(), None, None
        self.started = time.time()
        self.fresh = set()  # các lần bấm nút phải trả lời bằng tin mới, giữ nguyên tin cũ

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
        if update.callback_query or (update.message and (update.message.text or "").startswith("/")):
            ctx.user_data.pop("typing", None)  # bấm nút hoặc gõ lệnh khác là bỏ bước đang nhập dở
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
        if not lang:  # khách mới: theo ngôn ngữ của Telegram, đổi được ngay ở màn hình đầu
            lang = "vi" if (user.language_code or "vi").startswith("vi") else "en"
            self.store.set_lang(user.id, lang, user.full_name, user.username)
        return lang

    async def show_new(self, update, text, buttons=()):
        """Gửi tin mới và giữ nguyên tin cũ, để người dùng còn đọc lại được."""
        await update.effective_chat.send_message(text, reply_markup=InlineKeyboardMarkup(buttons) if buttons else None)

    async def show(self, update, text, buttons=(), photo=None):
        """Gửi màn hình. Bấm nút thì thay màn hình cũ, gõ chữ thì gửi tin mới."""
        markup, query, chat = InlineKeyboardMarkup(buttons) if buttons else None, update.callback_query, update.effective_chat
        old = query.message if query and update.update_id not in self.fresh else None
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
        lang = self.lang(update)
        if self.is_admin(update):
            keys = ReplyKeyboardMarkup([[A_TODO, A_ALL], [A_PRICE]], resize_keyboard=True, is_persistent=True)
            await update.effective_chat.send_message("⚙️ Phím quản trị nằm ở bên dưới.", reply_markup=keys)
        await self.home(update, ctx, lang)

    async def ask_lang(self, update):
        await self.show(update, "Chọn ngôn ngữ / Choose your language", [[btn(name, "l:" + code) for code, name in LANGS.items()]])

    async def cmd_lang(self, update, ctx):
        await self.ask_lang(update)

    async def cmd_help(self, update, ctx):
        await self.say(update, self.lang(update), "text_only" if ctx.user_data.get("typing") else "no_link")

    async def say(self, update, lang, key, **values):
        """Câu báo ngắn, luôn kèm lối về trang chính và lối hỏi admin."""
        first = [[btn(t(lang, "how_btn"), "how")]] if key in ("no_link", "general", "short") else []
        await self.show(update, t(lang, key, **values), [*first, [btn(t(lang, "human_btn"), "f"), btn(t(lang, "home_btn"), "h")]])

    def contact(self, lang):
        return InlineKeyboardButton(t(lang, "contact_btn"), url="https://t.me/" + self.cfg.support.lstrip("@"))

    def pages(self, base, page, more):
        row = [btn("‹", f"{base}:{page - 1}")] if page else []
        return [row + ([btn("›", f"{base}:{page + 1}")] if more else [])] if page or more else []

    async def home(self, update, ctx, lang):
        """Màn hình đầu: khách mới thấy lời chào, khách có đơn đang mở thấy đơn của mình."""
        ctx.user_data.pop("chosen", None)
        ctx.user_data.pop("typing", None)
        open_ = {p for p, _ in self.store.prices()}
        name = escape(update.effective_user.first_name or "")
        other = "en" if lang == "vi" else "vi"
        foot = [btn(t(lang, "how_btn"), "how"), btn("🌐 " + LANGS[other], "l:" + other)]
        orders = self.store.open_of(update.effective_user.id)
        if orders:
            shown = [[btn(self.line(o, lang), f"{'m' if o.state == WAIT and not o.claimed else 'o'}:{o.id}")] for o in orders[:3]]
            row = [btn(t(lang, "mine"), "ol:0")] + ([btn(t(lang, "all_btn"), "all")] if open_ else [])
            return await self.show(update, t(lang, "home_back", name=name, n=len(orders)), [*shown, row, foot])
        if not open_:
            return await self.show(update, t(lang, "closed"), [foot])
        first = [p for p in POPULAR if p in open_] or [p for p in PLATFORMS if p in open_][:6]
        buttons = [btn(platform_label(p, lang), "p:" + p) for p in first]
        if len(open_) > len(first):
            buttons.append(btn(t(lang, "more_btn", n=len(open_) - len(first)), "all"))
        await self.show(update, t(lang, "home", name=name), [*rows(buttons, 2), foot])

    async def all_platforms(self, update, lang):
        open_ = {p for p, _ in self.store.prices()}
        buttons = [btn(platform_label(p, lang), "p:" + p) for p in PLATFORMS if p in open_]
        await self.show(update, t(lang, "all" if buttons else "closed"), [*rows(buttons, 2), [btn(t(lang, "back"), "h")]])

    async def how_to(self, update, lang, platform=""):
        """Cách lấy link, riêng cho từng nền tảng nếu khách đã chọn."""
        title = platform_name(platform, lang) if platform in PLATFORMS else ""
        way = next((k for k, group in HOW_GROUPS.items() if platform in group), "share" if title else "any")
        text = t(lang, "how", name=" " + title if title else "", way=t(lang, "how_" + way))
        await self.show(update, text, [[btn(t(lang, "back"), "p:" + platform if title else "h")]])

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
        if await self.care_text(update, ctx, text, lang):
            return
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
            ctx.user_data["links"] = found_links[:8]
            names = [re.sub(r"^https?://(www\.)?", "", x, flags=re.I) for x in found_links[:8]]
            buttons = [[btn(n if len(n) <= 60 else n[:59] + "…", f"u:{i}")] for i, n in enumerate(names)]
            return await self.show(update, t(lang, "one", n=len(found_links)), [*buttons, [btn(t(lang, "home_btn"), "h")]])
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
                price=money(prices[order.platform, key][0]),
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
        """Mở một đơn ở đúng bước của nó: chọn dạng, xem lại, trả tiền, hoặc theo dõi."""
        note = note + "\n\n" if note else ""
        if order.state == DRAFT:
            return await self.pick_type(update, order, lang)
        if order.state not in UNPAID or order.claimed:
            return await self.follow(update, order, lang, note)
        if how or order.paid:
            return await self.pay_screen(update, order, lang, how, note)
        await self.review(update, order, lang, note)

    def about(self, order, lang):
        """Phần đầu của một đơn: số đơn, dạng, link, giá."""
        link = order.link if len(order.link) <= 160 else order.link[:160] + "…"
        return t(
            lang,
            "order",
            id=order.id,
            name=self.name(order, lang),
            link=escape(link) or t(lang, "wiped"),
            price=money(order.amount),
        )

    async def review(self, update, order, lang, note=""):
        """Khách xem lại link, dạng và giá trước khi trả tiền."""
        text = note + self.about(order, lang)
        text += (t(lang, "eta", eta=escape(eta(lang, order.eta))) if order.eta else "") + warranty(lang, order.days) + t(lang, "promise")
        buttons = [[btn(t(lang, "right_btn"), f"m:{order.id}:")]]
        if len(order.may) > 1:
            buttons.append([btn(t(lang, "retype_btn"), f"r:{order.id}")])
        buttons.append([btn(t(lang, "other_btn"), f"n:{order.id}"), btn(t(lang, "ask_first_btn"), f"q:{order.id}")])
        await self.show(update, text, [*buttons, [btn(t(lang, "policy_btn"), f"po:{order.id}"), btn(t(lang, "home_btn"), "h")]])

    async def pay_screen(self, update, order, lang, how, note=""):
        """Chỉ có số tiền và nơi chuyển."""
        cfg, buttons, photo = self.cfg, [], None
        ways = [w for w, on in (("bank", cfg.bank), ("usdt", cfg.usdt)) if on]
        how = how if how in ways else next(iter(ways), "")
        text = note + t(lang, "pay_head", id=order.id, name=self.name(order, lang), left=money(order.left))
        if order.paid:
            text += t(lang, "paid_part", paid=money(order.paid), price=money(order.amount))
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
        if how == "usdt" or (how == "bank" and not cfg.auto):
            buttons.append([btn(t(lang, "claim_btn"), f"c:{order.id}:{how}:{order.left}")])
        if cfg.test:
            text = "🧪 <b>CHẾ ĐỘ THỬ, KHÔNG CHUYỂN TIỀN</b>\n\n" + text
            buttons.append([btn("🧪 Giả lập tiền vào đủ", f"T:{order.id}:{order.left}")])
        buttons += [[btn(t(lang, w + "_btn"), f"m:{order.id}:{w}")] for w in ways if w != how]
        if order.paid:
            buttons.append([btn(t(lang, "stop_btn"), f"x:{order.id}")])
        back = btn(t(lang, "home_btn"), "h") if order.paid else btn(t(lang, "back"), f"o:{order.id}")
        await self.show(update, text, [*buttons, [self.ask_button(order, lang), back]], photo)

    def due_line(self, order, lang):
        """Ngày dự kiến xong, tính từ lúc nhận đủ tiền."""
        if order.state not in (NEW, DOING):
            return ""
        start = self.store.events(order.id, ("new",), 1)
        end = due(order.eta, start[0]["at"]) if start else None
        if not end:
            return ""
        return t(lang, "due", day=time.strftime("%d/%m", time.gmtime(end + 7 * 3600))) if end > time.time() else t(lang, "overdue")

    async def follow(self, update, order, lang, note=""):
        """Theo dõi đơn đã trả tiền hoặc đã đóng."""
        marks = {NEW: ("✅", "▫️", "▫️"), DOING: ("✅", "🔧", "▫️"), DONE: ("✅", "✅", "✅")}.get(order.state)
        text = note + self.about(order, lang)
        if order.state != CANCEL:
            text += warranty_until(lang, order) if order.state == DONE else warranty(lang, order.days)
        text += t(lang, "steps", a=marks[0], b=marks[1], c=marks[2]) if marks else ""
        text += t(lang, "state", state=self.state(order, lang)) + self.due_line(order, lang) + self.timeline(order, lang)
        if order.claimed and order.state in UNPAID:
            text += t(lang, "will_tell")
        if order.state == REFUND and not order.refund_to:
            text += t(lang, "send_payout")
        buttons = []
        if self.store.can_again(order):
            sure = self.store.confirmed(order.id)
            again = btn(t(lang, "back_again_btn" if sure else "again_btn"), f"g:{order.id}")
            buttons.append([again] if sure else [btn(t(lang, "gone_btn"), f"y:{order.id}"), again])
        buttons.append([self.ask_button(order, lang)])
        await self.show(update, text, [*buttons, [btn(t(lang, "mine"), "ol:0"), btn(t(lang, "home_btn"), "h")]])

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
            return await self.home(update, ctx, arg[0])
        if act in ("h", "p", "t"):
            await query.answer()
            return await self.browse(update, ctx, lang, act, arg)
        if act == "ol" and arg and arg[0].isdigit():
            await query.answer()
            return await self.cmd_mine(update, ctx, int(arg[0]))
        if act in ("all", "how"):
            await query.answer()
            return await (self.all_platforms(update, lang) if act == "all" else self.how_to(update, lang, *arg[:1]))
        if act == "f":
            await query.answer()
            ctx.user_data["typing"] = "feedback"
            return await self.show_new(update, t(lang, "human_ask"), [[btn(t(lang, "back"), "h")]])
        if act == "u":
            links = ctx.user_data.get("links", [])
            if not arg or not arg[0].isdigit() or int(arg[0]) >= len(links):
                return await stale()
            await query.answer()
            self.fresh.add(update.update_id)
            try:
                return await self.on_link(update, ctx, links[int(arg[0])], lang)
            finally:
                self.fresh.discard(update.update_id)
        if act == "po":
            await query.answer()
            return await self.cmd_policy(update, ctx, *arg[:1])
        if act == "w":
            await query.answer()
            return await self.wipe(update, lang, bool(arg))
        if act == "mu" and arg:
            return await self.mute(update, lang, arg[0] == "1")
        order = self.store.order(int(arg[0]), uid) if arg and arg[0].isdigit() else None
        if not order:
            return await stale()
        if act in ("q", "g", "s", "y"):
            return None if await self.care_button(update, ctx, lang, act, arg, order) else await stale()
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
            return await self.pay(update, order, lang, how=(arg[1] if len(arg) > 1 else "") or "any" if act == "m" else "")
        if act == "c":  # số tiền trên màn hình phải còn đúng
            new = self.store.claim(order.id, uid, arg[1]) if str(order.left) == arg[2] else None
            if not new:
                return await stale()
            await query.answer()
            self.wake.set()
            buttons = [[btn(t(lang, "view_btn"), f"o:{order.id}"), self.ask_button(order, lang)]]
            return await self.show(update, t(lang, "waiting", id=order.id), buttons)
        if act == "T" and self.cfg.test:
            ok = str(order.left) == arg[1] and self.store.confirm_money(order.id, order.left, uid)
            if not ok:
                return await stale()
            await query.answer()
            self.wake.set()
            return await self.pay(update, self.store.order(order.id), lang)
        if act == "n":  # sai link: bỏ đơn này, chờ link khác
            if not self.store.drop(order.id, uid):
                return await stale()
            await query.answer()
            return await self.show(update, t(lang, "other_link"), [[btn(t(lang, "how_btn"), "how"), btn(t(lang, "home_btn"), "h")]])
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
            amount, time_, days = prices[platform, key]
            return await self.show(
                update,
                t(
                    lang,
                    "ask_link",
                    name=f"{platform_label(platform, lang)} · {type_name(platform, key, lang)}",
                    price=money(amount),
                    eta=(t(lang, "eta", eta=escape(eta(lang, time_))) if time_ else "") + warranty(lang, days),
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
                update,
                t(lang, "choose", platform=platform_label(platform, lang)),
                [*buttons, [btn(t(lang, "how_btn"), "how:" + platform), btn(t(lang, "back"), "h")]],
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
            f"🔗 {escape(order.link) or '(đã xoá theo thời hạn lưu, hỏi khách nếu cần)'}",
            f"👤 {who} · <code>{order.user_id}</code>",
            f"💰 Giá: {money(order.amount)} · Đã trả: {money(order.paid)}",
            f"🕐 {vn_time(order.created)}",
        ]
        if order.days and order.state != CANCEL:
            lines.append((warranty_until("vi", order) or warranty("vi", order.days)).strip())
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
        lines += self.talk(order)
        i = order.id
        if order.state in UNPAID:
            buttons = [[btn("✅ Đã nhận đủ tiền", f"A:ask:got:{i}:{order.left}")]] + (
                [[btn("❌ Chưa thấy tiền", f"A:unseen:{i}")]] if order.claimed else []
            )
        elif order.state in (NEW, DOING):
            buttons = [
                [btn("✅ Nhận đơn", f"A:take:{i}") if order.state == NEW else btn("🎉 Xong", f"A:ask:done:{i}")],
                [btn("🔔 Báo tiến độ", f"A:up:{i}")],
                [btn("✏️ Sai dạng", f"A:wrong:{i}"), btn("🚫 Không làm được", f"A:ask:no:{i}")],
            ]
        elif order.state == DONE:
            buttons = [[btn("🔧 Làm lại", f"A:redo:{i}")]] if order.link else []
        else:
            buttons = [[btn("💸 Đã hoàn tiền", f"A:ask:back:{i}")]] if order.state == REFUND else []
        return "\n".join(lines), [*buttons, [btn("💬 Nhắn khách", f"A:reply:{i}"), btn("‹ Đơn cần làm", "A:list:todo:0")]]

    async def admin_order(self, update, oid, title=""):
        order = self.store.order(oid)
        if not order or order.state == DRAFT:
            return await self.show(update, f"Không có đơn #{oid}.", [[btn("⚙️ Quản trị", "A:home")]])
        await self.show(update, *self.card(order, title))

    async def on_admin(self, update, ctx, act, *arg):
        query, who = update.callback_query, update.effective_user.id
        if act == "cast":
            return await self.do_broadcast(update, ctx, arg[0])
        if act == "say" and arg and arg[0].isdigit():
            await query.answer()
            ctx.user_data["typing"] = {"do": SAY, "id": int(arg[0])}
            return await self.show_new(update, f"✍️ Viết câu trả lời cho khách <code>{arg[0]}</code>. Gõ /cancel để bỏ.")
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
                "done": "Khách sẽ được báo là đã xong và tự mở link kiểm tra lại.",
            }[what]
            return await self.show(
                update,
                f"<b>Đơn #{oid}</b>\n{CONFIRM[what]}?\n{detail}",
                [[btn("Đúng", ":".join(("A", what, oid, *left)))], [btn("‹ Quay lại", f"A:v:{oid}")]],
            )
        if act in ("reply", "up", "upd", "upw"):
            return await self.care_admin(update, ctx, act, oid, arg)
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
            "redo": lambda: store.reopen(oid, who),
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
            if (p, k) not in prices:
                return "chưa nhận"
            amount, time_, days = prices[p, k]
            cover = "BH vĩnh viễn" if days >= FOREVER else f"BH {days} ngày" if days else ""
            return " · ".join(filter(None, (money(amount), time_, cover)))

        if act == "pt":
            platform, key = arg
            ctx.user_data["typing"] = [platform, key]
            return await self.show(
                update,
                f"<b>{PLATFORMS[platform][0]} · {type_name(platform, key)}</b>\nĐang là: {escape(cost(platform, key))}\n\n"
                "Gửi giá mới, ví dụ:\n<code>500k</code>\n<code>1.500.000, 1-3 ngày, BH 30 ngày</code>\nBảo hành: <code>BH 7</code> hoặc <code>BH vĩnh viễn</code>, bỏ trống là không có.\nGửi <code>bỏ</code> để ngừng nhận dạng này.",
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
                update, "Chưa hiểu giá này. Ví dụ: <code>500k</code> hoặc <code>1.500.000, 1-3 ngày, BH 30 ngày</code> (thấp nhất 10.000đ)."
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
                f'💬 Tin nhắn từ <a href="tg://user?id={uid}">{escape(user["name"] or "Khách")}</a> (<code>{uid}</code>):\n{escape(words)}',
                [[btn("↩️ Trả lời", f"A:say:{uid}")]],
            )
        if kind == "user_say":
            lang = self.store.user(item["chat_id"])["lang"]
            return t(lang, kind, words=escape(data)), [[btn(t(lang, "answer_btn"), "f"), btn(t(lang, "home_btn"), "h")]]
        if kind in CARE_KINDS:
            return self.care_notice(kind, order, data)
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
            due=self.due_line(order, lang),
        )
        unpaid = kind in ("user_more", "user_short", "user_not_seen")
        first = btn(t(lang, "pay_btn"), f"m:{order.id}:") if unpaid else btn(t(lang, "view_btn"), f"o:{order.id}")
        buttons = [[first, self.ask_button(order, lang)]]
        if order.paid and order.state in UNPAID and unpaid:
            buttons.append([btn(t(lang, "stop_btn"), f"x:{order.id}")])
        return text, buttons

    async def flush(self):
        for item in self.store.notices():
            try:
                message = self.notice(item)
                if message is None:  # tới lúc gửi thì không còn cần nữa
                    self.store.notice_done(item["id"])
                    continue
                text, buttons = message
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
            except Exception:  # một thông báo hỏng không được chặn các thông báo sau
                log.exception("không dựng được thông báo %s", item["kind"])
                self.store.notice_later(item["id"], 600)
            else:
                self.store.notice_done(item["id"])

    async def send_loop(self):
        while True:
            self.wake.clear()
            try:
                self.remind()
                self.tidy()
                await self.flush()
            except Exception:
                log.exception("lỗi khi gửi thông báo")
            try:
                await asyncio.wait_for(self.wake.wait(), 15)
            except asyncio.TimeoutError:
                pass
