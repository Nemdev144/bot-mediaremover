"""Màn hình Telegram cho khách và admin."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from html import escape
from pathlib import Path
from urllib.parse import quote

import httpx
from telegram import BotCommandScopeChat, InlineKeyboardButton, InlineKeyboardMarkup, LinkPreviewOptions, ReplyKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.error import BadRequest, Conflict, Forbidden, NetworkError, RetryAfter, TelegramError, TimedOut
from telegram.ext import (
    Application,
    ApplicationHandlerStop,
    CallbackQueryHandler,
    CommandHandler,
    Defaults,
    MessageHandler,
    PreCheckoutQueryHandler,
    TypeHandler,
    filters,
)

from .care import CARE_KINDS, GIVE, Care
from .catalog import PLATFORMS, money, parse_price, parse_table, platform_label, platform_name, price_note, type_name, usd, web_prices
from .commands import ADMIN_MENU, MENUS, USER_MENU, Commands, menu
from .deal import DEAL_KINDS, MAX_WORDS, TEST_LINE, Deal, offer_line
from .payments import Receiver, pay_code, qr_png
from .paypal import PaypalError, PaypalMixin
from .stars import Stars, star_text
from .store import BY_STARS, CANCEL, CHECK, DOING, DONE, DRAFT, QUOTE, REFUND, REFUNDED, UNPAID, WAIT, Store
from .tap import answer
from .texts import ABOUT, FLAGS, ICON, IN_VIETNAMESE, INTRO, LANGS, T, day, due, state, t, warranty, warranty_until
from .web import LOGIN_LIFE, Web

log = logging.getLogger(__name__)
POPULAR = ("facebook", "tiktok", "instagram", "youtube", "maps")
HOW_GROUPS = {"hold": ("telegram", "discord"), "bar": ("blogger", "wordpress", "website"), "serp": ("serp",)}
A_QUOTE, A_TODO, A_ALL, A_STATS = "📨 Chờ chốt", "🔧 Đang làm", "📋 Tất cả đơn", "📊 Thống kê"
# Các mục đơn, chia giống web: (tên, mục của store, lời giải thích)
LISTS = {
    "quote": (A_QUOTE, "talk", "chờ bạn báo giá hoặc chờ khách đồng ý"),
    "check": ("💰 Chờ xác nhận tiền", "check", "tiền đã vào hoặc khách báo đã chuyển"),
    "todo": (A_TODO, "doing", "đơn đã trả tiền, và đơn khách báo chưa xong"),
    "refund": ("💸 Cần hoàn tiền", "refund", "trả tiền cho khách rồi bấm xác nhận trong đơn"),
}
ADMIN_KEYS = [[A_QUOTE, A_TODO], [A_ALL, A_STATS]]
OLD_KEYS = {
    "💬 Chờ báo giá": A_QUOTE,
    "💬 Đang trao đổi": A_QUOTE,
    "🛠 Đơn cần làm": A_TODO,
    "💰 Bảng giá": A_STATS,
}  # phím của bản trước còn nằm trên máy admin
CONFIRM = {
    "got": "Xác nhận đã nhận đủ tiền",
    "no": "Không làm được, hoàn tiền",
    "back": "Đã chuyển tiền hoàn cho khách",
    "done": "Hoàn thành",
    "deny": "Không nhận đơn này",
    "over": "Đã trả lại khoản dư cho khách",
    "backx": "Đã trả tiền cho khách bằng cách khác",
}
PAGE = 8


def rows(buttons, width=1):
    return [buttons[i : i + width] for i in range(0, len(buttons), width)]


def btn(text, data):
    return InlineKeyboardButton(text, callback_data=data)


def is_id(text):
    """Số trong nút bấm; nút tự chế có thể chứa bất cứ thứ gì."""
    return text.isascii() and text.isdigit() and len(text) < 12


def vn_time(stamp):
    return time.strftime("%H:%M %d/%m/%Y", time.gmtime(stamp + 7 * 3600))


class Bot(Commands, Care, Deal, Stars, PaypalMixin):
    def __init__(self, cfg, store: Store, web: httpx.AsyncClient | None = None):
        self.cfg, self.store, self.web = cfg, store, web
        store.dollar = cfg.usdt_rate
        self.wake, self.receiver, self.webapi, self.sender, self.intro = asyncio.Event(), None, None, None, None
        self.started = self.alive = time.time()
        self.errors, self.conflict, self.deaf = 0, 0.0, 0.0
        self.busy, self.locks = {}, {}  # số tin có link đang chờ, và khoá, theo từng khách
        self.sent, self.hold, self.star_checked, self.star_told = set(), 0.0, 0.0, set()

    # ----- khởi động

    def build(self, builder=None):
        app = (
            (builder or Application.builder())
            .token(self.cfg.token)
            .concurrent_updates(128)  # khách trả sao phải được trả lời trong 10 giây dù người khác gửi dồn link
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
        app.add_handler(CommandHandler("baogia", self.cmd_quotes, private & admin))
        app.add_handler(CommandHandler("viec", self.cmd_todo, private & admin))
        app.add_handler(CommandHandler("gia", self.cmd_price, private & admin))
        app.add_handler(CommandHandler(["login", "web"], self.cmd_web, private & admin))
        self.add_commands(app, private, admin)
        app.add_handler(PreCheckoutQueryHandler(self.pre_checkout))
        app.add_handler(MessageHandler(private & filters.SUCCESSFUL_PAYMENT, self.star_payment))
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
        self.receiver = Receiver(self.cfg, self.store, lambda: loop.call_soon_threadsafe(self.wake.set), self.health)
        self.webapi = Web(self, loop) if self.cfg.web_secret else None
        self.intro = asyncio.create_task(self.introduce(app.bot))
        for admin in self.cfg.admins:
            try:
                await app.bot.set_my_commands(menu(ADMIN_MENU + USER_MENU), scope=BotCommandScopeChat(admin))
            except BadRequest:
                log.warning("admin %s chưa bấm /start với bot", admin)
            except TelegramError as exc:
                log.warning("chưa đặt được lệnh cho admin: %s", exc)
        self.sender = asyncio.create_task(self.send_loop())

    async def introduce(self, tg):
        """Danh sách lệnh và lời giới thiệu của từng ngôn ngữ. Chạy riêng, để mạng chậm không giữ bot lại."""
        few = asyncio.Semaphore(4)

        async def send(call, *args, **where):
            async with few:
                for wait in (1, 5, 0):
                    try:
                        return await call(*args, **where)
                    except TelegramError as exc:
                        if not wait or not isinstance(exc, NetworkError) or isinstance(exc, BadRequest):
                            return log.warning("chưa cập nhật được lời giới thiệu %s: %s", where, exc)
                        await asyncio.sleep(wait)

        await asyncio.gather(
            send(tg.set_my_commands, menu(MENUS["en"])),
            send(tg.delete_my_commands, language_code="en"),
            *(send(tg.set_my_commands, menu(MENUS[code]), language_code=code) for code in MENUS if code != "en"),
            *(send(tg.set_my_short_description, ABOUT[code], language_code=code or None) for code in ABOUT),
            *(send(tg.set_my_description, INTRO[code], language_code=code or None) for code in INTRO),
        )

    async def stop(self, app):
        if self.intro:
            self.intro.cancel()
        if self.receiver:
            await asyncio.to_thread(self.receiver.stop)
        if self.webapi:
            await asyncio.to_thread(self.webapi.stop)
        if self.sender:
            self.sender.cancel()
            await asyncio.gather(self.sender, return_exceptions=True)
        await self.web.aclose()

    async def on_error(self, update, ctx):
        log.error("lỗi khi xử lý tin nhắn", exc_info=ctx.error)
        if isinstance(ctx.error, Conflict):
            self.conflict = time.time()
        elif type(ctx.error) not in (NetworkError, TimedOut):  # mạng chập chờn thì bot tự thử lại
            self.errors += 1
        if isinstance(update, Update) and update.effective_chat:
            try:
                await ctx.bot.send_message(update.effective_chat.id, t(self.lang(update), "error"))
            except TelegramError:
                pass

    async def pulse(self):
        """Mỗi phút hỏi Telegram một lần, để biết bot còn sống thật chứ không chỉ còn chạy."""
        if time.time() - self.alive < 60:
            return
        try:
            waiting = (await self.app.bot.get_webhook_info()).pending_update_count
            self.alive = time.time()
            self.deaf = (self.deaf or self.alive) if waiting else 0.0  # Telegram còn giữ tin mà bot không lấy
        except TelegramError as exc:
            log.warning("chưa liên lạc được với Telegram: %s", type(exc).__name__)

    def health(self):
        """(ổn?, chi tiết) cho nơi canh chừng bot. Được gọi từ luồng của cổng HTTP."""
        now, trouble = time.time(), ""
        if now - self.alive > 240:
            trouble = "telegram"
        elif now - self.conflict < 110:
            trouble = "conflict"
        elif (now - self.started > 60 and not self.app.updater.running) or (self.deaf and now - self.deaf > 240):
            trouble = "polling"
        copies = [p.stat().st_mtime for p in Path("backup").glob("*.db")]
        age = {"backup": int((now - max(copies)) / 3600)} if copies else {}
        return not trouble, {"result": trouble or "up", "started": int(self.started), "errors": self.errors, **age}

    async def gate(self, update, ctx):
        """Chạy trước mọi lệnh: chặn khách bị khoá, và khi đang thử thì chỉ cho admin vào."""
        user = update.effective_user
        if update.message and update.message.successful_payment:
            return  # tiền đã trừ thì luôn phải ghi, kể cả khi khách vừa bị chặn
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
            code = (user.language_code or "vi").lower().split("-")[0]
            lang = code if code in LANGS else "en"
            self.store.set_lang(user.id, lang, user.full_name, user.username)
        return lang

    async def admin_keys(self, update):
        keys = ReplyKeyboardMarkup(ADMIN_KEYS, resize_keyboard=True, is_persistent=True)
        await update.effective_chat.send_message("⚙️ Phím quản trị nằm ở bên dưới.", reply_markup=keys)

    async def show_new(self, update, text, buttons=()):
        """Gửi tin mới và giữ nguyên tin cũ, để người dùng còn đọc lại được."""
        await update.effective_chat.send_message(text, reply_markup=InlineKeyboardMarkup(buttons) if buttons else None)

    async def show(self, update, text, buttons=(), photo=None):
        """Gửi màn hình, trả về số tin. Bấm nút thì thay màn hình cũ, gõ chữ thì gửi tin mới."""
        markup, query, chat = InlineKeyboardMarkup(buttons) if buttons else None, update.callback_query, update.effective_chat
        old = query.message if query else None
        if old and self.is_admin(update):
            self.store.card_off(chat.id, old.message_id)
        if old and not photo and getattr(old, "text", None):
            try:
                await query.edit_message_text(text, reply_markup=markup)
                return old.message_id
            except BadRequest as exc:
                if "not modified" in str(exc).lower():
                    return old.message_id
        if photo:
            sent = await chat.send_photo(photo, caption=text, reply_markup=markup)
        else:
            sent = await chat.send_message(text, reply_markup=markup)
        if old:
            await self.erase(chat.id, old.message_id)
        return sent.message_id

    async def erase(self, chat, message):
        """Xoá một tin của bot; quá 48 giờ Telegram không cho xoá thì gỡ nút, để không ai bấm nhầm thẻ cũ."""
        try:
            await self.app.bot.delete_message(chat, message)
        except TelegramError:
            try:
                await self.app.bot.edit_message_reply_markup(chat, message)
            except TelegramError:
                pass

    async def refresh_cards(self, oid, but=0):
        """Đơn vừa đổi ở nơi khác (web, khách, admin khác): sửa thẻ của đơn trong khung chat cho khớp."""
        order = self.store.order(oid)
        text, buttons = self.card(order)
        for chat, message in self.store.cards_of(oid):
            if chat == but:
                continue
            try:
                await self.app.bot.edit_message_text(text, chat, message, reply_markup=InlineKeyboardMarkup(buttons))
            except TelegramError as exc:
                if "not modified" not in str(exc).lower():
                    log.warning("chưa sửa được thẻ đơn %s: %s", oid, type(exc).__name__)

    async def cmd_web(self, update, ctx):
        """Link đăng nhập web admin, dùng một lần."""
        if not self.cfg.web_secret:
            return await self.show(update, "Web admin chưa được nối với bot.")
        url = f"{self.cfg.web_url}/{self.store.login_new(update.effective_user.id, LOGIN_LIFE)}/"
        text = f"🔐 <b>Đăng nhập web admin</b>\n\nLink dùng một lần, hết hạn sau {LOGIN_LIFE // 60} phút. Đừng gửi link này cho ai."
        if url.startswith("https://"):
            return await self.show(update, text, [[InlineKeyboardButton("🖥 Mở web admin", url=url)]])
        await self.show(update, f"{text}\n\n<code>{url}</code>")  # chạy thử trên máy: Telegram không nhận nút tới localhost

    async def new_card(self, chat, oid, message):
        """Mỗi đơn chỉ còn một thẻ trong khung chat của admin."""
        old = self.store.card_set(chat, oid, message)
        if old:
            await self.erase(chat, old)

    def name(self, order, lang="vi"):
        if order.platform not in PLATFORMS:
            return t(lang, "other")
        return platform_label(order.platform, lang) + (" · " + type_name(order.platform, order.key, lang) if order.key else "")

    def short_link(self, order):
        return escape(order.link if len(order.link) <= 160 else order.link[:160] + "…")

    # ----- khách: lệnh và menu

    async def cmd_start(self, update, ctx):
        ctx.user_data.clear()
        # Web mở bot bằng ?start=nềntảng_ngônngữ. Khách đã dùng bot thì giữ ngôn ngữ họ đang chọn.
        new = not self.store.find_user(str(update.effective_user.id))
        came, user = re.fullmatch(rf"([a-z]{{1,20}})_({'|'.join(LANGS)})", " ".join(ctx.args or ())), update.effective_user
        if came and new:
            self.store.set_lang(user.id, came[2], user.full_name, user.username)
            await self.menu_in(update, came[2])
        lang = self.lang(update)
        if self.is_admin(update):
            await self.admin_keys(update)
        elif new and not came:  # khách mới chọn ngôn ngữ trước; bấm từ web thì theo ngôn ngữ đang xem trên web
            return await self.ask_lang(update)
        await (self.from_web(update, lang, came[1]) if came and came[1] in PLATFORMS else self.home(update, ctx, lang))
        if not came:
            await self.menu_in(update, lang)  # khách từng đổi ngôn ngữ giữ danh sách lệnh riêng, nên làm mới ở đây

    async def from_web(self, update, lang, platform):
        """Khách bấm từ trang dịch vụ trên web: nói luôn cách lấy link của nền tảng đó."""
        way = t(lang, "how_" + next((k for k, group in HOW_GROUPS.items() if platform in group), "share"))
        name = escape(update.effective_user.first_name or "")
        await self.show(
            update,
            t(lang, "from_web", name=name, platform=platform_name(platform, lang), way=way),
            [
                [btn(t(lang, "all_btn"), "all"), btn(t(lang, "mine"), "ol:0")],
                [self.lang_button(lang), *self.contact(lang)],
            ],
        )

    async def ask_lang(self, update):
        buttons = [btn(f"{FLAGS[code]} {name}", "l:" + code) for code, name in LANGS.items()]
        await self.show(update, "👋 <b>MediaRemover</b>\n\n🌐 Choose your language / Chọn ngôn ngữ", rows(buttons, 2))

    def lang_button(self, lang):
        """Luôn có chữ Language, để ai lỡ chọn nhầm thứ tiếng không đọc được vẫn tìm ra."""
        return btn(t(lang, "lang") + ("" if lang == "en" else " / Language"), "lg")

    async def menu_in(self, update, lang):
        """Danh sách lệnh theo ngôn ngữ khách chọn trong bot, kể cả khi Telegram của họ dùng ngôn ngữ khác."""
        if self.is_admin(update):  # admin giữ danh sách có lệnh quản trị
            return
        try:
            await update.get_bot().set_my_commands(menu(MENUS[lang]), scope=BotCommandScopeChat(update.effective_chat.id))
        except TelegramError as exc:
            log.warning("chưa đổi được danh sách lệnh: %s", type(exc).__name__)

    async def cmd_lang(self, update, ctx):
        await self.ask_lang(update)

    async def cmd_help(self, update, ctx):
        lang, sent = self.lang(update), update.message
        if sent.photo and not ctx.user_data.get("typing"):
            if sent.media_group_id and ctx.user_data.get("album") == sent.media_group_id:  # cả album chỉ trả lời một lần
                return
            ctx.user_data["album"] = sent.media_group_id
            return await self.show(update, t(lang, "no_photo"), [[btn(t(lang, "how_btn"), "how"), *self.contact(lang)]])
        await self.say(update, lang, "text_only" if ctx.user_data.get("typing") else "no_link")

    async def say(self, update, lang, key, **values):
        """Câu báo ngắn, luôn kèm lối về trang chính và lối hỏi admin."""
        first = [[btn(t(lang, "how_btn"), "how")]] if key in ("no_link", "general") else []
        await self.show(update, t(lang, key, **values), [*first, [*self.contact(lang), btn(t(lang, "home_btn"), "h")]])

    def contact(self, lang, oid=0):
        """Nút mở thẳng Telegram của admin, câu nhắn có sẵn số đơn. Danh sách rỗng nếu chưa đặt SUPPORT."""
        if not self.cfg.support:
            return []
        words = "?text=" + quote(t(lang, "ask_words", id=oid)) if oid else ""
        return [InlineKeyboardButton(t(lang, "contact_btn"), url=f"https://t.me/{self.cfg.support.lstrip('@')}{words}")]

    def pages(self, base, page, more):
        row = [btn("‹", f"{base}:{page - 1}")] if page else []
        return [row + ([btn("›", f"{base}:{page + 1}")] if more else [])] if page or more else []

    async def home(self, update, ctx, lang):
        """Màn hình đầu: khách mới thấy lời chào, khách có đơn đang mở thấy đơn của mình."""
        ctx.user_data.pop("typing", None)
        name = escape(update.effective_user.first_name or "")
        foot = [[btn(t(lang, "how_btn"), "how"), self.lang_button(lang)], self.contact(lang)]
        foot = [r for r in foot if r]
        orders = self.store.open_of(update.effective_user.id)
        if orders:
            shown = [[btn(self.line(o, lang), f"o:{o.id}")] for o in orders[:3]]
            row = [btn(t(lang, "mine"), "ol:0"), btn(t(lang, "all_btn"), "all")]
            return await self.show(update, t(lang, "home_back", name=name, n=len(orders)), [*shown, row, *foot])
        buttons = [btn(platform_label(p, lang), "how:" + p) for p in POPULAR]
        buttons.append(btn(t(lang, "more_btn", n=len(PLATFORMS) - len(POPULAR)), "all"))
        await self.show(update, t(lang, "home", name=name), [*rows(buttons, 2), *foot])

    async def all_platforms(self, update, lang):
        buttons = [btn(platform_label(p, lang), f"how:{p}:all") for p in PLATFORMS]
        await self.show(update, t(lang, "all"), [*rows(buttons, 2), [btn(t(lang, "back"), "h")]])

    async def how_to(self, update, lang, platform="", back="h"):
        """Cách lấy link, riêng cho từng nền tảng nếu khách đã chọn."""
        title = platform_name(platform, lang) if platform in PLATFORMS else ""
        way = next((k for k, group in HOW_GROUPS.items() if platform in group), "share" if title else "any")
        text = t(lang, "how", name=" " + title if title else "", way=t(lang, "how_" + way))
        await self.show(update, text, [[btn(t(lang, "back"), "all" if back == "all" else "h")]])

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

    def line(self, order, lang=None):
        """`lang` là ngôn ngữ của khách; không có thì là dòng cho admin."""
        return f"#{order.id} · {self.name(order, lang or 'vi')} · {self.state(order, lang)}"

    def state(self, order, lang=None):
        if order.claimed and order.state in UNPAID:
            return "🔍 " + t(lang or "vi", "claimed")
        return f"{ICON[order.state]} {state(lang, order.state)}"

    async def open_number(self, update, oid, lang):
        """Gõ số đơn là mở đơn. Khách chỉ mở được đơn của mình."""
        if self.is_admin(update):
            return await self.admin_order(update, oid)
        order = self.store.order(oid, update.effective_user.id)
        if not order or order.state == DRAFT:
            return await self.show(update, t(lang, "not_yours"), [[btn(t(lang, "mine"), "ol:0"), btn(t(lang, "home_btn"), "h")]])
        await self.pay(update, order, lang)

    # ----- khách: nhận link

    async def on_text(self, update, ctx):
        text = (update.message.text or update.message.caption or "").strip()
        lang = self.lang(update)
        menu = {T["send"]: self.home, T["mine"]: self.cmd_mine, T["lang"]: self.cmd_lang}
        for names, action in menu.items():
            if text in names:
                ctx.user_data.pop("typing", None)
                return await (action(update, ctx, lang) if action == self.home else action(update, ctx))
        if self.is_admin(update):
            if text in OLD_KEYS:
                text = OLD_KEYS[text]
                await self.admin_keys(update)
            on = update.message.reply_to_message  # trả lời thẳng vào thẻ đơn là nhắn cho khách của đơn đó
            oid = self.store.card_order(update.effective_chat.id, on.message_id) if on else None
            if oid:
                ctx.user_data.pop("typing", None)
                return await self.reply_to(update, oid, text[:MAX_WORDS])
        if await self.care_text(update, ctx, text, lang):
            return
        if self.is_admin(update):
            admin = {A_QUOTE: self.cmd_quotes, A_TODO: self.cmd_todo, A_ALL: self.admin_all, A_STATS: self.cmd_stats}.get(text)
            if admin:
                ctx.user_data.pop("typing", None)
                return await admin(update, ctx)
            if ctx.user_data.get("typing"):
                return await self.save_price(update, ctx, text)
        number = re.fullmatch(r"(?:(?:đơn|don|order)\s*)?#?\s*([0-9]{1,8})", text, re.IGNORECASE)
        if number:
            return await self.open_number(update, int(number[1]), lang)
        await self.on_link(update, ctx, text, lang)

    async def pay(self, update, order, lang, how="", note=""):
        """Mở một đơn ở đúng bước của nó: chờ báo giá, đã có giá, trả tiền, hoặc theo dõi."""
        note = note + "\n\n" if note else ""
        if order.state == QUOTE:
            return await self.quoting(update, order, lang, note)
        if order.state not in UNPAID or order.claimed:
            return await self.follow(update, order, lang, note)
        if how in self.ways(order):
            return await self.pay_screen(update, order, lang, how, note)
        text, buttons = self.offer(order, lang)
        await self.show(update, note + text, buttons)

    # ----- tiền: khách tiếng Anh xem bằng đô theo tỷ giá lúc báo giá, khách Việt xem bằng đồng; sổ sách luôn là đồng

    def cash(self, order, amount, lang):
        return money(amount) if lang == "vi" else usd(amount, order.rate or self.cfg.usdt_rate)

    def foreign(self, order):
        """Khách của đơn này đang xem giá bằng đô."""
        return bool(order.rate or self.cfg.usdt_rate) and self.store.user(order.user_id)["lang"] != "vi"

    def both(self, order, amount):
        """Cho admin: '$200 (5.200.000đ)' nếu khách thấy giá đô, còn lại chỉ có tiền đồng."""
        return f"{self.cash(order, amount, 'en')} ({money(amount)})" if self.foreign(order) else money(amount)

    def shown(self, order):
        return f"\n🌐 Khách thấy giá <b>{self.cash(order, order.amount, 'en')}</b>." if self.foreign(order) else ""

    def ways(self, order, lang="vi"):
        cfg = self.cfg
        ways = (("bank", cfg.bank), ("stars", cfg.stars_rate), ("paypal", self.paypal_ok(order)), ("usdt", cfg.usdt))
        ways = [w for w, on in ways if on]
        # Khách nước ngoài thấy cách họ dùng được trước, chuyển khoản Việt Nam để cuối.
        return ways if lang == "vi" else sorted(ways, key=("paypal", "usdt", "stars", "bank").index)

    def about(self, order, lang):
        """Phần đầu của một đơn: số đơn, dạng, link, giá."""
        link = order.link if len(order.link) <= 160 else order.link[:160] + "…"
        return t(
            lang,
            "order",
            id=order.id,
            name=self.name(order, lang),
            link=escape(link) or t(lang, "wiped"),
        ) + (t(lang, "price", price=self.cash(order, order.amount, lang)) if order.amount else "")

    @staticmethod
    def fake_money(order):
        return [btn("🧪 Giả lập tiền vào đủ", f"T:{order.id}:{order.left}")]

    def payout(self, order, lang):
        """Cách khách nhận lại tiền: sao tự về tài khoản, còn lại cần nơi nhận."""
        return t(lang, "payout_stars" if order.refund_to == BY_STARS else "payout_bank")

    def refund_button(self, order, lang):
        """Khách nhắn thẳng tài khoản admin, câu nhắn có sẵn số đơn và số tiền."""
        if order.refund_to == BY_STARS or not self.cfg.support:
            return self.contact(lang, order.id)
        words = quote(t(lang, "refund_words", id=order.id, paid=self.cash(order, order.owed, lang)))
        return [InlineKeyboardButton(t(lang, "refund_btn"), url=f"https://t.me/{self.cfg.support.lstrip('@')}?text={words}")]

    def refund_detail(self, order):
        rows_ = self.store.stars_of(order.id)
        rest = max(0, order.owed - sum(r["amount"] for r in rows_))
        if not rows_:
            return f"Số tiền đã hoàn: <b>{self.both(order, order.owed)}</b>"
        text = f"Bot trả ngay <b>{star_text(sum(r['stars'] for r in rows_))} sao</b> về tài khoản Telegram của khách."
        return text + (f"\nPhần còn lại <b>{money(rest)}</b> bạn phải tự chuyển trước khi bấm Đúng." if rest else "")

    async def pay_screen(self, update, order, lang, how, note=""):
        """Chỉ có số tiền và nơi chuyển."""
        cfg, buttons, photo = self.cfg, [], None
        text = note + t(lang, "pay_head", id=order.id, name=self.name(order, lang), left=self.cash(order, order.left, lang))
        if order.paid:
            text += t(lang, "paid_part", paid=self.cash(order, order.paid, lang), price=self.cash(order, order.amount, lang))
        if how == "bank":
            code = pay_code(order.id)
            text += t(
                lang,
                "bank",
                bank=escape(cfg.bank_name),
                no=escape(cfg.account_no),
                owner=escape(cfg.account_name),
                left=money(order.left) if lang == "vi" else usd(order.left, 0),  # ngân hàng Việt Nam chỉ nhận tiền đồng
                code=code,
            )
            text += t(lang, "auto") if cfg.auto else ""
            photo = await asyncio.to_thread(qr_png, cfg, code, order.left)
        elif how == "usdt":
            try:
                usdt, arrived = await self.usdt_due(order)
            except PaypalError as exc:
                log.error("không lấy được số USDT cho đơn %s: %s", order.id, exc)
                words, buttons = self.offer(order, lang, without="usdt")
                return await self.show(update, t(lang, "usdt_down") + "\n\n" + words, buttons)
            now = self.store.order(order.id)
            if arrived:  # tiền đã tới ví, khách không phải gửi lần nữa
                now = self.store.claim(order.id, order.user_id, "usdt") or now
                self.wake.set()
            if now.state not in UNPAID or now.claimed or now.left != order.left:
                return await self.pay(update, now, lang)
            text += t(
                lang,
                "usdt",
                network=escape(cfg.usdt_network),
                address=escape(cfg.usdt_address),
                usdt=usdt,
            )
        if how == "usdt" or (how == "bank" and not cfg.auto):
            buttons.append([btn(t(lang, "claim_btn"), f"c:{order.id}:{how}:{order.left}")])
        if cfg.test:
            text = TEST_LINE + text
            buttons.append(self.fake_money(order))
        back = btn(t(lang, "other_way_btn" if len(self.ways(order)) > 1 else "back"), f"o:{order.id}")
        await self.show(update, text, [*buttons, [*self.contact(lang, order.id), back]], photo)

    def work_start(self, order):
        """Lúc nhận đủ tiền; đơn làm lại theo bảo hành thì là lúc bắt đầu làm lại. 0 nếu không phải đơn đang làm."""
        start = 0
        for e in self.store.events(order.id, ("new", "doing", "done"), 50) if order.state == DOING else ():
            start = 0 if e["kind"] == "done" else start or e["at"]
        return start

    def deadline(self, order):
        """Hạn làm xong, None nếu không có."""
        start = self.work_start(order)
        return due(order.eta, start) if start else None

    def due_line(self, order, lang):
        """Ngày dự kiến xong, tính từ lúc nhận đủ tiền."""
        end = self.deadline(order)
        if not end:
            return ""
        return t(lang, "due", day=day(lang, end)) if end > time.time() else t(lang, "overdue")

    async def follow(self, update, order, lang, note=""):
        """Theo dõi đơn đã trả tiền hoặc đã đóng."""
        marks = {CHECK: ("🔍", "▫️", "▫️"), DOING: ("✅", "🔧", "▫️"), DONE: ("✅", "✅", "✅")}.get(order.state)
        text = note + self.about(order, lang)
        if order.state != CANCEL and order.amount:
            text += warranty_until(lang, order) if order.state == DONE else warranty(lang, order.days)
        text += t(lang, "steps", a=marks[0], b=marks[1], c=marks[2]) if marks else ""
        text += t(lang, "state", state=self.state(order, lang)) + self.due_line(order, lang) + self.timeline(order, lang)
        if order.claimed and order.state in UNPAID:
            text += t(lang, "will_tell")
        if order.state == REFUND and not order.refund_to:
            text += t(lang, "send_payout")
        elif order.state == REFUND and order.refund_to == BY_STARS:
            text += t(lang, "stars_coming")
        buttons = []
        if self.store.can_again(order):
            sure = self.store.confirmed(order.id)
            again = btn(t(lang, "back_again_btn" if sure else "again_btn"), f"g:{order.id}")
            buttons.append([again] if sure else [btn(t(lang, "gone_btn"), f"y:{order.id}"), again])
        buttons.append(self.refund_button(order, lang) if order.state == REFUND else self.contact(lang, order.id))
        await self.show(update, text, [*buttons, [btn(t(lang, "mine"), "ol:0"), btn(t(lang, "home_btn"), "h")]])

    # ----- mọi nút bấm

    async def on_button(self, update, ctx):
        query, uid = update.callback_query, update.effective_user.id
        lang, (act, *arg) = self.lang(update), (query.data or "").split(":")
        if query.message is None or query.message.chat.type != "private":
            return await answer(query)
        if act == "A":
            if not self.is_admin(update):
                return await answer(query)
            return await self.on_admin(update, ctx, *arg)

        async def stale():
            await answer(query, t(lang, "old"), show_alert=True)

        if act == "l" and arg and arg[0] in LANGS:
            await answer(query)
            self.store.set_lang(uid, arg[0], update.effective_user.full_name, update.effective_user.username)
            await self.home(update, ctx, arg[0])
            return await self.menu_in(update, arg[0])
        if act == "lg":
            await answer(query)
            return await self.ask_lang(update)
        if act == "h":
            await answer(query)
            return await self.home(update, ctx, lang)
        if act == "ol" and arg and is_id(arg[0]):
            await answer(query)
            return await self.cmd_mine(update, ctx, int(arg[0]))
        if act in ("all", "how"):
            await answer(query)
            return await (self.all_platforms(update, lang) if act == "all" else self.how_to(update, lang, *arg[:2]))
        if act in ("f", "q", "to"):  # nút hỏi đáp của bản trước
            await answer(query)
            return await self.cmd_support(update, ctx)
        if act == "po":
            await answer(query)
            return await self.cmd_policy(update, ctx, *arg[:1])
        if act == "w":
            await answer(query)
            return await self.wipe(update, lang, bool(arg))
        if act == "mu" and arg:
            return await self.mute(update, lang, arg[0] == "1")
        order = self.store.order(int(arg[0]), uid) if arg and is_id(arg[0]) else None
        if not order or order.state == DRAFT:
            return await stale()
        if act in ("g", "s", "y"):
            return None if await self.care_button(update, ctx, lang, act, arg, order) else await stale()
        if act in ("o", "m"):
            await answer(query)
            if act == "m" and arg[1:] == ["stars"] and self.cfg.stars_rate and order.state in UNPAID and not order.claimed:
                return await self.send_invoice(update, order, lang)
            if act == "m" and arg[1:] == ["paypal"] and self.paypal_ok(order) and order.state in UNPAID and not order.claimed:
                return await self.send_paypal(update, order, lang)
            return await self.pay(update, order, lang, how=(arg[1] if len(arg) > 1 else "") if act == "m" else "")
        if act == "c":  # số tiền trên màn hình phải còn đúng
            new = self.store.claim(order.id, uid, arg[1]) if arg[2:] == [str(order.left)] else None
            if not new:
                return await stale()
            await answer(query)
            self.wake.set()
            buttons = [[btn(t(lang, "view_btn"), f"o:{order.id}"), *self.contact(lang, order.id)]]
            return await self.show(update, t(lang, "waiting", id=order.id), buttons)
        if act == "T" and self.cfg.test:
            ok = str(order.left) == arg[1] and self.store.confirm_money(order.id, order.left, 0)
            if not ok:
                return await stale()
            await answer(query)
            self.wake.set()
            return await self.pay(update, self.store.order(order.id), lang)
        if act == "d" and order.state == WAIT and not order.paid and not order.claimed:
            await answer(query)
            return await self.ask_drop(update, order, lang)
        if act in ("d", "dy"):
            if act == "dy" and arg[1:] != [str(order.v)]:  # giá vừa đổi sau khi hỏi
                return await stale()
            new = self.store.drop(order.id, uid)
            if not new:
                return await stale()
            await answer(query)
            self.wake.set()
            await self.refresh_cards(order.id)
            return await self.pay(update, new, lang)
        if act == "x":
            if order.state not in UNPAID or not order.paid:
                return await stale()
            await answer(query)
            return await self.show(
                update,
                t(lang, "sure_stop", id=order.id, paid=self.cash(order, order.owed, lang)),
                [[btn(t(lang, "yes_stop"), f"xx:{order.id}")], [btn(t(lang, "back"), f"o:{order.id}")]],
            )
        if act == "xx":
            new = self.store.cancel(order.id, uid)
            if not new:
                return await stale()
            await answer(query)
            self.wake.set()
            return await self.pay(update, new, lang)
        await stale()

    # ----- admin

    async def cmd_admin(self, update, ctx):
        s, tabs = self.store.stats(), self.store.tab_counts()
        lines = [f"{name}: <b>{tabs[tab]}</b> đơn" for name, tab, _ in LISTS.values()]
        lists = [btn(f"{name} ({tabs[tab]})", f"A:list:{kind}:0") for kind, (name, tab, _) in LISTS.items()]
        await self.show(
            update,
            f"⚙️ <b>Quản trị</b>{' · 🧪 chế độ thử' if self.cfg.test else ''}\n\n"
            + "\n".join(lines)
            + f"\n\n💵 Tiền vào hôm nay: <b>{money(s['today'])}</b>\n"
            f"👥 Khách: {s['users']}\n\nGõ số đơn, ví dụ <code>1001</code>, để mở nhanh một đơn.",
            [
                *rows(lists, 2),
                [btn(A_ALL, "A:list:all:0"), btn(A_STATS, "A:stats:month")],
                [btn("💵 Giá gợi ý", "A:prices"), btn("❔ Danh sách lệnh", "A:help")],
                [btn("🔄 Làm mới", "A:home"), *([btn("🖥 Mở web admin", "A:web")] if self.cfg.web_secret else [])],
            ],
        )

    async def cmd_quotes(self, update, ctx):
        await self.admin_list(update, "quote")

    async def cmd_todo(self, update, ctx):
        await self.admin_list(update, "todo")

    async def admin_all(self, update, ctx):
        await self.admin_list(update, "all")

    async def admin_list(self, update, kind, page=0):
        if kind in LISTS:
            name, tab, what = LISTS[kind]
            title = f"<b>{name}</b>: {what}"
            orders = self.store.quotes(PAGE + 1, page * PAGE) if kind == "quote" else self.store.tab(tab, PAGE + 1, page * PAGE)
        else:
            title, orders = "📋 <b>Tất cả đơn</b>, mới nhất ở trên", self.store.recent(PAGE + 1, page * PAGE)
        tabs = self.store.tab_counts()
        others = [btn(f"{name} ({tabs[tab]})", f"A:list:{k}:0") for k, (name, tab, _) in LISTS.items() if k != kind and tabs[tab]]
        await self.show(
            update,
            title if orders else title + "\n\nKhông có đơn nào.",
            [[btn(self.line(o) + self.short_due(o), f"A:v:{o.id}")] for o in orders[:PAGE]]
            + self.pages("A:list:" + kind, page, len(orders) > PAGE)
            + rows(others, 2)
            + [[btn("⚙️ Quản trị", "A:home")]],
        )

    def short_due(self, order):
        end = self.deadline(order)
        return time.strftime(" · hạn %d/%m", time.gmtime(end + 7 * 3600)) if end else ""

    def who(self, order):
        user = self.store.user(order.user_id)
        name = f'<a href="tg://user?id={order.user_id}">{escape(user["name"][:60] or "Khách")}</a>'
        # Khách không đặt username thì hiện ID, để còn dùng được /admin_block.
        name += f" @{escape(user['username'])}" if user["username"] else f" · <code>{order.user_id}</code>"
        return name + ("" if user["lang"] == "vi" else f"\n🌐 Khách dùng tiếng {IN_VIETNAMESE[user['lang']]}")

    def card_money(self, order):
        """Dòng tiền và dòng hẹn của thẻ đơn."""
        paid = (
            "đã trả đủ"
            if not order.left
            else f"đã trả {self.both(order, order.paid)}, còn thiếu {self.both(order, order.left)}"
            if order.paid
            else "chưa trả"
        )
        lines = [f"💰 {self.both(order, order.amount)}, {paid}"]
        end, terms = self.deadline(order), []
        if end:
            terms.append(("⏱ Xong trước " if end > time.time() else "⚠️ Trễ hẹn từ ") + time.strftime("%d/%m", time.gmtime(end + 7 * 3600)))
        elif order.eta and order.state in UNPAID:
            terms.append(f"⏱ {escape(order.eta)}")
        if order.days and order.state != CANCEL:
            terms.append((warranty_until("vi", order) or warranty("vi", order.days)).strip())
        return lines + ([" · ".join(terms)] if terms else [])

    def card(self, order, title=""):
        """Thẻ đơn của admin: chỉ những gì cần cho bước đang đứng, và một việc chính ở nút trên cùng."""
        i, v = order.id, order.v
        icon, name = self.state(order).split(" ", 1)
        lines = [f"<b>{title}</b>\n"] if title else []
        lines += [
            f"{icon} <b>Đơn #{i} · {name}</b>\n",
            self.name(order),
            f"🔗 {escape(order.link) or '(đã xoá theo thời hạn lưu, hỏi khách nếu cần)'}",
            f"👤 {self.who(order)}",
        ]
        if order.state == QUOTE and not order.sure:
            lines.append(f"⚠️ {escape(order.note[:1].upper() + order.note[1:]) or 'Bot chưa chắc dạng này'}, mở link xem trước.")
        if order.state == QUOTE:
            refs = web_prices(order.platform, order.may)
            if len(refs) == 1 == len(order.may):
                lines.append(f"📌 Tham khảo trên web: {refs[0][1]}")
            elif refs:
                lines.append("📌 Tham khảo trên web:\n" + "\n".join(f"• {name}: {price}" for name, price in refs))
        if order.amount:
            lines += self.card_money(order)
        if order.over:
            lines.append(f"⚠️ Cần trả lại khách {money(order.over)} {'vào sau khi đã hoàn' if order.state == REFUNDED else 'trả dư'}.")
        if order.claimed and order.state in UNPAID:
            if order.claimed == "usdt" and self.cfg.usdt:
                lines.append(f"Khách báo đã chuyển <b>{self.usdt_text(order)} USDT</b> ({escape(self.cfg.usdt_network)}).")
            else:
                lines.append(f"Khách báo đã chuyển khoản <b>{money(order.left)}</b>, nội dung <code>{pay_code(i)}</code>.")
        if order.state == REFUND:
            lines.append(
                f"Cần hoàn: <b>{self.both(order, order.owed)}</b>"
                + ("" if order.refund_to == BY_STARS else "\nKhách được mời nhắn thẳng bạn để nhận tiền. Trả xong thì bấm nút bên dưới.")
            )
            for p in self.store.paypal_of(i):
                lines.append(
                    f"🅿️ Khách trả bằng PayPal {escape(p['usd'])}, mã <code>{escape(p['id'])}</code>. Tìm mã này trong PayPal rồi bấm Hoàn tiền."
                )
        stars = sum(r["stars"] for r in self.store.stars_of(i))
        if stars:
            lines.append(f"⭐ Trả bằng {star_text(stars)} sao")
        lines += self.talk(order)
        say, deny = btn("✉️ Gửi tin", f"A:reply:{i}"), btn("✖️ Không nhận", f"A:ask:deny:{i}:{v}")
        talking = btn("‹ Chờ chốt", "A:list:quote:0")
        waits_money = order.state == CHECK or order.state in UNPAID
        where = (
            ("Chờ xác nhận tiền", "check")
            if waits_money
            else ("Cần hoàn tiền", "refund")
            if order.state == REFUND
            else ("Đang làm", "todo")
        )
        doing = btn("‹ " + where[0], f"A:list:{where[1]}:0")
        got = btn("✅ Đã nhận đủ tiền", f"A:ask:got:{i}:{order.left}")
        if order.state == QUOTE:
            buttons = [[btn("💰 Báo giá", f"A:price:{i}:{v}")], [say, deny], [talking]]
        elif order.state in UNPAID and order.claimed:
            buttons = [[got], [btn("❌ Chưa thấy tiền", f"A:unseen:{i}"), say], [doing]]
        elif order.state in UNPAID and order.paid:
            buttons = [[got], [say, doing]]
        elif order.state in UNPAID:
            buttons = [[got], [btn("✏️ Sửa giá", f"A:price:{i}:{v}"), deny], [talking]]
        elif order.state == CHECK:
            buttons = [[btn("✅ Xác nhận, lên đơn", f"A:ok:{i}")], [btn("❌ Không nhận, hoàn tiền", f"A:ask:no:{i}")], [say, doing]]
        elif order.state == DOING:
            buttons = [[btn("✅ Hoàn thành", f"A:ask:done:{i}"), btn("❌ Không làm được", f"A:ask:no:{i}")], [say, doing]]
        else:
            buttons = [[say, doing]]
            if order.state == DONE and order.link:
                buttons.insert(0, [btn("🔧 Làm lại", f"A:redo:{i}")])
            if order.state == REFUND:
                buttons.insert(0, [btn(f"⭐ Hoàn {star_text(stars)} sao" if stars else "💸 Đã hoàn tiền", f"A:ask:back:{i}")])
        if order.over:
            buttons.insert(-1, [btn(f"💸 Đã trả lại {money(order.over)}", f"A:ask:over:{i}:{order.over}")])
        return "\n".join(lines), buttons

    async def admin_order(self, update, oid, title="", extra=()):
        order = self.store.order(oid)
        if not order or order.state == DRAFT:
            return await self.show(update, f"Không có đơn #{oid}.", [[btn("⚙️ Quản trị", "A:home")]])
        text, buttons = self.card(order, title)
        message = await self.show(update, text, [*extra, *buttons])
        await self.new_card(update.effective_chat.id, oid, message)

    async def on_admin(self, update, ctx, act, *arg):
        query, who = update.callback_query, update.effective_user.id
        if act == "cast":
            return await self.do_broadcast(update, ctx, arg[0])
        if act == "stats":
            await answer(query)
            ctx.user_data.pop("typing", None)
            return await self.cmd_stats(update, ctx, *arg[:1])
        if act == "web":
            await answer(query)
            return await self.cmd_web(update, ctx)
        if act in ("home", "list", "help"):
            await answer(query)
            ctx.user_data.pop("typing", None)
            if act == "list":
                return await self.admin_list(update, arg[0], int(arg[1]))
            return await {"home": self.cmd_admin, "help": self.cmd_guide}[act](update, ctx)
        if act == "give" and arg and is_id(arg[0]):
            await answer(query)
            ctx.user_data["typing"] = {"do": GIVE, "id": int(arg[0])}
            return await self.show_new(update, "🔗 Khoản này của đơn nào? Gõ số đơn, ví dụ <code>2001</code>. Gõ /cancel để bỏ.")
        if act in ("prices", "pp", "pt", "table"):
            await answer(query)
            return await self.admin_price(update, ctx, act, arg)
        store = self.store
        oid = int(arg[1] if act == "ask" else arg[0])
        if not store.order(oid):  # nút từ một cơ sở dữ liệu cũ
            return await answer(query, f"Không có đơn #{oid}.", show_alert=True)
        if act == "ask":
            what, oid, *left = arg
            await answer(query)
            order = store.order(int(oid))
            detail = {
                "got": f"Số tiền: <b>{self.both(order, left[0])}</b>" if left else "",
                "no": f"Cần hoàn cho khách: <b>{self.both(order, order.owed)}</b>",
                "over": f"Số tiền: <b>{money(order.over)}</b>. Khách sẽ được báo.",
                "backx": f"Số tiền: <b>{money(order.owed)}</b>. Bot sẽ không trả sao cho đơn này nữa.",
                "back": self.refund_detail(order),
                "deny": "Đơn sẽ đóng và khách được báo. Khách chưa trả đồng nào.",
                "done": "Khách sẽ được báo là đã xong và tự mở link kiểm tra lại.",
            }[what]
            return await self.show(
                update,
                f"<b>Đơn #{oid}</b>\n{CONFIRM[what]}?\n{detail}",
                [[btn("Đúng", ":".join(("A", what, oid, *left)))], [btn("‹ Quay lại", f"A:v:{oid}")]],
            )
        if act == "price":
            order = store.order(oid)
            if str(order.v) != arg[1] or order.state not in (QUOTE, WAIT) or order.paid or order.claimed:
                await answer(query, "Đơn đã đổi, đây là bản mới nhất.", show_alert=True)
                return await self.admin_order(update, oid)
            await answer(query)
            return await self.ask_price(update, ctx, order)
        if act == "back" and store.stars_of(oid) and store.order(oid).state == REFUND:
            for row in store.stars_of(oid):
                if not await self.return_stars(row):
                    other = [[btn("💸 Đã trả bằng cách khác", f"A:ask:backx:{oid}")]]
                    return await self.admin_order(update, oid, "⚠️ Telegram chưa trả được sao, bạn bấm lại sau ít phút", other)
        if act == "reply":
            return await self.care_admin(update, ctx, oid)
        if act == "v":
            await answer(query)
            return await self.admin_order(update, oid)
        actions = {
            "done": lambda: store.finish(oid, who),
            "redo": lambda: store.reopen(oid, who),
            "no": lambda: store.refuse(oid, who),
            "back": lambda: store.refunded(oid, who),
            "backx": lambda: store.refunded(oid, who),
            "over": lambda: store.over_returned(oid, int(arg[1]), who),
            "unseen": lambda: store.unclaim(oid, who),
            "sug": lambda: self.sug(oid, int(arg[1]), arg[2], who),
            "deny": lambda: store.deny(oid, int(arg[1]), who),
            "ok": lambda: store.approve(oid, who),
            "got": lambda: store.confirm_money(oid, int(arg[1]), who),
        }
        ok = act in actions and actions[act]()
        await answer(query, None if ok else "Đơn đã đổi trạng thái.", show_alert=not ok)
        self.wake.set()
        await self.admin_order(update, oid)
        if ok:
            await self.refresh_cards(oid, but=update.effective_chat.id)

    # ----- admin: bảng giá

    async def cmd_price(self, update, ctx):
        await self.admin_price(update, ctx, "prices", ())

    async def admin_price(self, update, ctx, act, arg, note=""):
        prices = self.store.prices()
        ctx.user_data.pop("typing", None)
        back = [btn("‹ Quay lại", "A:prices")]

        def cost(p, k):
            if (p, k) not in prices:
                return "chưa có"
            return offer_line(*prices[p, k])

        if act == "pt":
            platform, key = arg
            ctx.user_data["typing"] = [platform, key]
            return await self.show(
                update,
                f"<b>{PLATFORMS[platform][0]} · {type_name(platform, key)}</b>\nĐang là: {escape(cost(platform, key))}\n\n"
                "Gửi giá mới, ví dụ:\n<code>500k</code>\n<code>1.500.000, 1-3 ngày, BH 30 ngày</code>\nBảo hành: <code>BH 7</code> hoặc <code>BH vĩnh viễn</code>, bỏ trống là không có.\nGửi <code>bỏ</code> để xoá giá gợi ý này.",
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
            note + f"💰 <b>Bảng giá</b>: {len(prices)}/{total} dạng đã có giá.\nGiá ở đây chỉ để gợi ý khi bạn báo giá, khách không thấy.",
            [*rows(buttons, 2), [btn("📝 Nhập cả bảng", "A:table"), btn("⚙️ Quản trị", "A:home")]],
        )

    async def save_price(self, update, ctx, text):
        typing = ctx.user_data["typing"]
        if typing == "table":
            table, wrong = parse_table(text, self.cfg.usdt_rate)
            self.store.set_prices(table)
            if table:
                self.store.wrote(update.effective_user.id, f"sửa {len(table)} giá gợi ý từ bảng")
            note = f"Đã lưu {len(table)} giá.\n" + ("Dòng chưa hiểu:\n" + escape("\n".join(wrong)[:1500]) + "\n" if wrong else "") + "\n"
            return await self.admin_price(update, ctx, "prices", (), note)
        platform, key = typing
        try:
            price = parse_price(text, self.cfg.usdt_rate)
        except ValueError:
            return await self.show(
                update, "Chưa hiểu giá này. Ví dụ: <code>500k</code> hoặc <code>1.500.000, 1-3 ngày, BH 30 ngày</code> (thấp nhất 10.000đ)."
            )
        self.store.set_prices({(platform, key): price})
        self.store.wrote(update.effective_user.id, price_note(platform, key, price))
        await self.admin_price(update, ctx, "pp", (platform,), "Đã lưu.\n\n")

    # ----- gửi thông báo trong hàng chờ

    def notice(self, item):
        kind, data = item["kind"], item["data"]
        order = self.store.order(item["order_id"]) if item["order_id"] else None
        if kind == "admin_unknown":
            amount, content, row, hint = (*json.loads(data), 0, 0)[:4]
            why = f"có mã của đơn #{hint}, nhưng đơn đó đang chưa có giá" if hint else "không khớp đơn nào"
            return (
                f"⚠️ Tiền vào <b>{money(amount)}</b> {why}.\nNội dung: {escape(content) or '(trống)'}\n\nTìm ra đơn thì bấm nút dưới để cộng tiền vào đơn đó.",
                [[btn("🔗 Gắn vào đơn", f"A:give:{row}")]] * bool(row) + [[btn(f"🧾 Mở đơn #{hint}", f"A:v:{hint}")]] * bool(hint),
            )
        if kind == "admin_note":
            return escape(data), [[btn(f"🧾 Mở đơn #{order.id}", f"A:v:{order.id}")]] if order else []
        if kind == "broadcast":
            return escape(data), []
        if kind == "user_say":
            lang = self.store.user(item["chat_id"])["lang"]
            return t(lang, kind, words=escape(data)), [[*self.contact(lang), btn(t(lang, "home_btn"), "h")]]
        if kind in DEAL_KINDS:
            return self.deal_notice(kind, order, data)
        if kind in CARE_KINDS:
            return self.care_notice(kind, order, data)
        if kind.startswith("admin_"):
            title = {
                "admin_new": f"💰 Khách đã trả đủ {money(order.paid)}, "
                + ("bạn xác nhận để lên đơn" if order.state == CHECK else "đơn đã được xác nhận"),
                "admin_claim": "🔍 Khách báo đã trả tiền, cần kiểm tra",
                "admin_extra": f"⚠️ Tiền vào thêm {money(data or 0)} cho đơn này",
                "admin_refund": "💸 Khách cần hoàn tiền",
                "admin_short": f"💰 Mới nhận {money(data or 0)}, còn thiếu {money(order.left)}",
                "admin_due": "⏰ Đơn đã trễ hẹn" if (self.deadline(order) or time.time() + 1) < time.time() else "⏰ Đơn sắp tới hẹn",
            }[kind]
            return self.card(order, title)
        lang = self.store.user(order.user_id)["lang"]
        text = t(
            lang,
            kind,
            id=order.id,
            name=self.name(order, lang),
            price=self.cash(order, order.amount, lang),
            payout=self.payout(order, lang),
            paid=self.cash(order, int(data or order.paid) if kind == "user_refunded" else order.owed, lang),
            left=self.cash(order, order.left, lang),
            data=self.cash(order, data or 0, lang),
            due=self.due_line(order, lang),
        )
        unpaid = kind in ("user_short", "user_not_seen")
        first = btn(t(lang, "pay_btn"), f"m:{order.id}:") if unpaid else btn(t(lang, "view_btn"), f"o:{order.id}")
        buttons = [self.refund_button(order, lang), [first]] if kind == "user_refund" else [[first, *self.contact(lang, order.id)]]
        if order.paid and order.state in UNPAID and unpaid:
            buttons.append([btn(t(lang, "stop_btn"), f"x:{order.id}")])
        return text, buttons

    async def flush(self):
        if time.time() < self.hold:
            return
        for item in self.store.notices():
            if item["id"] in self.sent:  # đã gửi rồi nhưng lần trước chưa xoá được khỏi hàng chờ
                self.store.notice_done(item["id"])
                self.sent.discard(item["id"])
                continue
            try:
                message = self.notice(item)
                if message is None:  # tới lúc gửi thì không còn cần nữa
                    self.store.notice_done(item["id"])
                    continue
                text, buttons = message
                sent = await self.app.bot.send_message(
                    item["chat_id"], text, reply_markup=InlineKeyboardMarkup(buttons) if buttons else None
                )
            except RetryAfter as exc:  # Telegram bảo chờ thì cả hàng cùng chờ
                wait = getattr(exc.retry_after, "total_seconds", lambda at=exc.retry_after: at)()
                self.hold = time.time() + wait + 1
                return log.warning("Telegram bảo chờ %s giây", wait)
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
                self.errors += 1
                self.store.notice_later(item["id"], 600)
            else:
                self.sent.add(item["id"])
                self.store.notice_done(item["id"])
                if item["order_id"] and item["kind"].startswith("admin_") and item["kind"] != "admin_note":
                    await self.new_card(item["chat_id"], item["order_id"], sent.message_id)
                self.sent.discard(item["id"])

    async def send_loop(self):
        while True:
            self.wake.clear()
            try:
                self.remind()
                self.slow()
                if self.tidy():
                    await self.return_unneeded_stars()
                await self.flush()
                await self.pulse()
                if time.time() - self.star_checked > 3600:
                    self.star_checked = time.time()
                    await self.missed_stars()
            except Exception:
                log.exception("lỗi khi gửi thông báo")
                self.errors += 1
            try:
                await asyncio.wait_for(self.wake.wait(), 15)
            except asyncio.TimeoutError:
                pass
