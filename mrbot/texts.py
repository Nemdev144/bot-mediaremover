"""Chữ khách nhìn thấy: (tiếng Việt, tiếng Anh). Chữ của admin viết thẳng trong bot.py."""

LANGS = {"vi": "Tiếng Việt", "en": "English"}
T = {
    "support_text": (
        "💬 <b>Hỗ trợ</b>\nCần hỏi về đơn, bạn gửi kèm số đơn để được trả lời nhanh hơn. Có thể nhắn ngay tại đây bằng lệnh /feedback.",
        "💬 <b>Support</b>\nPlease include your order number so we can help faster. You can also write to us here with /feedback.",
    ),
    "site_btn": ("🌐 Website", "🌐 Website"),
    "contact_btn": ("💬 Liên hệ hỗ trợ", "💬 Contact support"),
    "home_btn": ("🏠 Trang chính", "🏠 Home"),
    "drop_btn": ("🗑 Huỷ đơn", "🗑 Cancel order"),
    "steps": ("\n\n{a} Thanh toán  ›  {b} Xử lý  ›  {c} Hoàn tất", "\n\n{a} Payment  ›  {b} Processing  ›  {c} Completed"),
    "send": ("🔗 Gửi link mới", "🔗 New link"),
    "mine": ("📦 Đơn của tôi", "📦 My orders"),
    "lang": ("🌐 Ngôn ngữ", "🌐 Language"),
    "hello": (
        "👋 Chào <b>{name}</b>, đây là bot của <b>MediaRemover</b>.\n\n1️⃣ Gửi link cần gỡ\n2️⃣ Xem giá và thanh toán\n3️⃣ Bot báo bạn khi bắt đầu và khi xong",
        "👋 Hi <b>{name}</b>, welcome to <b>MediaRemover</b>.\n\n1️⃣ Send the link to remove\n2️⃣ See the price and pay\n3️⃣ Get a message when we start and when it is done",
    ),
    "home": (
        "🔗 <b>Dán link cần gỡ vào đây</b>\nhoặc chọn nền tảng bên dưới:",
        "🔗 <b>Paste the link you want removed</b>\nor choose a platform below:",
    ),
    "closed": ("Bot đang cập nhật bảng giá, bạn quay lại sau nhé.", "Our price list is being updated. Please come back later."),
    "choose": ("<b>{platform}</b>\nBạn cần gỡ gì?", "<b>{platform}</b>\nWhat should be removed?"),
    "ask_link": (
        "<b>{name}</b>\n\n💰 Giá: <b>{price}</b>{eta}\n\n🔗 Gửi link cần gỡ vào đây.",
        "<b>{name}</b>\n\n💰 Price: <b>{price}</b>{eta}\n\n🔗 Send the link here.",
    ),
    "eta": ("\n⏱ Thời gian: {eta}", "\n⏱ Time: {eta}"),
    "back": ("‹ Quay lại", "‹ Back"),
    "no_link": ("🔗 Bot chưa thấy link. Bạn dán link đầy đủ vào đây nhé.", "🔗 I can't see a link. Please paste the full link."),
    "one": ("☝️ Mỗi đơn chỉ một link. Bạn gửi từng link một nhé.", "☝️ One link per order. Please send them one at a time."),
    "general": (
        "Đây là trang chung, không phải nội dung cụ thể. Bạn mở đúng nội dung cần gỡ rồi chép link.",
        "This is a general page. Open the exact content and copy its link.",
    ),
    "unpriced": ("Hiện bot chưa nhận loại link này.", "We don't take this kind of link yet."),
    "short": (
        "Bot chưa mở được link rút gọn này. Bạn mở link rồi chép địa chỉ đầy đủ gửi lại nhé.",
        "I couldn't open this short link. Please open it and send the full address.",
    ),
    "many": ("Bạn tạo hơi nhiều đơn rồi. Thử lại sau một giờ nhé.", "Too many orders. Please try again in an hour."),
    "exists": ("Link này đã có đơn.", "You already have an order for this link."),
    "differs": (
        "⚠️ Link này là <b>{real}</b>, không phải {chosen}. Giá tính theo link.",
        "⚠️ This link is <b>{real}</b>, not {chosen}. The price follows the link.",
    ),
    "which": ("🤔 Link này trên <b>{platform}</b> là gì?", "🤔 What is this link on <b>{platform}</b>?"),
    "order": (
        "🧾 <b>Đơn #{id}</b>\n\n{name}\n🔗 {link}\n💰 Giá: <b>{price}</b>{eta}",
        "🧾 <b>Order #{id}</b>\n\n{name}\n🔗 {link}\n💰 Price: <b>{price}</b>{eta}",
    ),
    "paid_part": ("\n✅ Đã trả: {paid}\n➕ Còn thiếu: <b>{left}</b>", "\n✅ Paid: {paid}\n➕ Remaining: <b>{left}</b>"),
    "state": ("\n\nTrạng thái: <b>{state}</b>", "\n\nStatus: <b>{state}</b>"),
    "how": ("\n\nChọn cách trả tiền:", "\n\nChoose how to pay:"),
    "bank_btn": ("🏦 Chuyển khoản QR", "🏦 Bank transfer (QR)"),
    "usdt_btn": ("💵 USDT", "💵 USDT"),
    "bank": (
        "\n\n{bank}\nSố tài khoản: <code>{no}</code>\nTên: {owner}\nSố tiền: <b>{left}</b>\nNội dung: <code>{code}</code>\n\nGiữ đúng số tiền và nội dung.",
        "\n\n{bank}\nAccount: <code>{no}</code>\nName: {owner}\nAmount: <b>{left}</b>\nTransfer note: <code>{code}</code>\n\nKeep the amount and note exactly as shown.",
    ),
    "auto": (" Tiền vào là bot tự báo.", " You will be notified once it arrives."),
    "usdt": (
        "\n\nMạng: <b>{network}</b>\nĐịa chỉ: <code>{address}</code>\nSố tiền: <code>{usdt}</code> USDT\n\nBot phải nhận đúng số này. Chuyển xong bấm nút bên dưới.",
        "\n\nNetwork: <b>{network}</b>\nAddress: <code>{address}</code>\nAmount: <code>{usdt}</code> USDT\n\nThis exact amount must arrive. Press the button after sending.",
    ),
    "claim_btn": ("✅ Tôi đã chuyển", "✅ I have paid"),
    "claimed": ("Đang kiểm tra tiền", "Checking payment"),
    "retype_btn": ("🔁 Chọn lại dạng", "🔁 Change type"),
    "method_btn": ("💳 Đổi cách trả", "💳 Change payment method"),
    "stop_btn": ("↩️ Không làm nữa, hoàn tiền", "↩️ Cancel and refund"),
    "sure_stop": ("Dừng đơn #{id} và hoàn lại {paid}?", "Cancel order #{id} and refund {paid}?"),
    "yes_stop": ("Đúng, hoàn tiền", "Yes, refund"),
    "none": ("📦 Bạn chưa có đơn nào.\nGửi một link để bắt đầu.", "📦 You have no orders yet.\nSend a link to start."),
    "list": ("📦 <b>Đơn của bạn</b>\nBấm vào đơn để xem chi tiết.", "📦 <b>Your orders</b>\nTap an order for details."),
    "old": ("Nút này đã cũ, đơn đã thay đổi.", "This button is out of date."),
    "refund_saved": ("Đã gửi nơi nhận tiền của đơn #{id} cho admin.", "Refund details for order #{id} have been sent."),
    "error": ("Có lỗi, bạn thử lại nhé.", "Something went wrong. Please try again."),
    "user_paid": (
        "✅ Đã nhận đủ tiền đơn #{id}. Chúng tôi sẽ xem link và báo bạn khi bắt đầu.",
        "✅ Payment received for order #{id}. We will review the link and tell you when we start.",
    ),
    "user_short": ("Đã nhận {data} cho đơn #{id}, còn thiếu <b>{left}</b>.", "Received {data} for order #{id}. <b>{left}</b> remaining."),
    "user_not_seen": (
        "Chưa thấy tiền của đơn #{id}. Bạn kiểm tra lại giao dịch, rồi bấm “Tôi đã chuyển” khi tiền đã đi.",
        "We can't see the payment for order #{id} yet. Please check it and press “I have paid” again.",
    ),
    "user_doing": ("🔧 Đơn #{id} đang được xử lý.", "🔧 Order #{id} is in progress."),
    "user_done": ("🎉 Đơn #{id} đã xong. Bạn mở lại link để kiểm tra nhé.", "🎉 Order #{id} is complete. Please open the link to check."),
    "user_more": (
        "Link của đơn #{id} thật ra là <b>{name}</b>, giá {price}. Bạn đã trả {paid}, cần trả thêm <b>{left}</b>.",
        "The link in order #{id} is actually <b>{name}</b>, priced at {price}. You paid {paid}; <b>{left}</b> remains.",
    ),
    "user_refund": (
        "Đơn #{id} sẽ được hoàn {paid}. Nhắn vào đây nơi nhận tiền: tên ngân hàng, số tài khoản, tên chủ tài khoản (hoặc địa chỉ USDT kèm mạng).",
        "Order #{id} will be refunded {paid}. Reply with your bank, account number and name (or USDT address and network).",
    ),
    "user_refunded": ("Đã hoàn {paid} của đơn #{id}.", "{paid} for order #{id} has been refunded."),
    "guide": (
        "<b>Cách dùng</b>\n1. Dán link cần gỡ vào đây.\n2. Bot báo giá, bạn chọn cách trả tiền.\n3. Nhận đủ tiền, chúng tôi bắt đầu xử lý và báo bạn khi xong.\n\n"
        "/don đơn của tôi\n/search tìm đơn\n/profile tài khoản\n/support liên hệ hỗ trợ\n/feedback gửi góp ý\n/ngonngu đổi ngôn ngữ\n/cancel bỏ bước đang làm",
        "<b>How it works</b>\n1. Paste the link you want removed.\n2. See the price and choose how to pay.\n3. Once paid, we start and tell you when it is done.\n\n"
        "/orders my orders\n/search find an order\n/profile account\n/support contact us\n/feedback send feedback\n/language change language\n/cancel cancel this step",
    ),
    "profile": (
        "👤 <b>{name}</b>\nID: <code>{id}</code>\n\n📦 Đơn đã đặt: {orders}\n⏳ Đang mở: {open}\n✅ Đã xong: {done}",
        "👤 <b>{name}</b>\nID: <code>{id}</code>\n\n📦 Orders: {orders}\n⏳ Open: {open}\n✅ Completed: {done}",
    ),
    "search_how": (
        "🔎 Gõ số đơn hoặc link, ví dụ:\n<code>/search 1001</code>",
        "🔎 Type an order number or link, for example:\n<code>/search 1001</code>",
    ),
    "found": ("Tìm thấy:", "Found:"),
    "not_found": ("Không tìm thấy đơn nào.", "No matching orders."),
    "feedback_ask": (
        "Bạn viết góp ý hoặc câu hỏi vào đây. Gõ /cancel để bỏ.",
        "Write your feedback or question here. Type /cancel to stop.",
    ),
    "feedback_done": ("Đã gửi cho admin, cảm ơn bạn.", "Sent. Thank you."),
    "feedback_wait": ("Bạn chờ một chút rồi gửi tiếp nhé.", "Please wait a moment before sending again."),
    "support": ("\nHỗ trợ: {who}", "\nSupport: {who}"),
}
STATES = {
    "wait": ("Chờ thanh toán", "Awaiting payment"),
    "more": ("Chờ trả thêm", "Extra payment needed"),
    "new": ("Chờ nhận xử lý", "Paid, in queue"),
    "doing": ("Đang làm", "In progress"),
    "done": ("Xong", "Completed"),
    "refund": ("Chờ hoàn tiền", "Refund pending"),
    "refunded": ("Đã hoàn tiền", "Refunded"),
    "cancel": ("Đã huỷ", "Cancelled"),
}
ICON = {"wait": "⏳", "more": "➕", "new": "📥", "doing": "🔧", "done": "✅", "refund": "💸", "refunded": "↩️", "cancel": "✖️"}
# Hiện trước khi khách bấm Start, và ở trang thông tin của bot.
ABOUT = {
    "": "Gỡ nội dung trên mạng xã hội và website. Gửi link, xem giá, thanh toán ngay trong bot.",
    "en": "Content removal for social media and websites. Send a link, see the price, pay in the bot.",
}
INTRO = {
    "": "MediaRemover nhận gỡ nội dung trên Facebook, TikTok, Instagram, YouTube, Google Maps và nhiều nền tảng khác.\n\n"
    "• Gửi link, xem giá ngay\n• Thanh toán trong bot\n• Theo dõi đơn và nhận tin khi xong\n\nBấm Start để bắt đầu.",
    "en": "MediaRemover handles content removal on Facebook, TikTok, Instagram, YouTube, Google Maps and more.\n\n"
    "• Send a link and see the price\n• Pay in the bot\n• Track your order and get updates\n\nTap Start to begin.",
}


def t(lang, key, **values):
    return T[key][0 if lang == "vi" else 1].format(**values)


def state(lang, key):
    return STATES[key][0 if lang == "vi" else 1]


def eta(lang, text):
    if lang != "vi":
        for vi, en in (("ngày làm việc", "working days"), ("ngày", "days"), ("giờ", "hours"), ("tuần", "weeks")):
            text = text.replace(vi, en)
    return text
