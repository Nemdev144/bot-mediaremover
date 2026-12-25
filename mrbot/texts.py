"""Chữ khách nhìn thấy: (tiếng Việt, tiếng Anh). Chữ của admin viết thẳng trong bot.py."""

import re
import time

from .catalog import FOREVER

LANGS = {"vi": "Tiếng Việt", "en": "English"}
T = {
    "home": (
        "👋 Chào <b>{name}</b>, đây là <b>MediaRemover</b>.\n\n🔗 <b>Dán link cần gỡ vào đây</b>, bot báo giá ngay.\nChưa có link thì chọn nền tảng để xem giá.\n\n🔒 Bot chỉ cần link, đừng gửi mật khẩu hay mã đăng nhập.",
        "👋 Hi <b>{name}</b>, this is <b>MediaRemover</b>.\n\n🔗 <b>Paste the link you want removed</b> and see the price right away.\nNo link yet? Choose a platform to see prices.\n\n🔒 Only the link is needed. Never send a password or login code.",
    ),
    "home_back": (
        "👋 Chào lại <b>{name}</b>! Bạn có <b>{n}</b> đơn đang mở.\n\n🔗 Dán link mới vào đây, hoặc bấm vào đơn để xem:",
        "👋 Welcome back, <b>{name}</b>! Open orders: <b>{n}</b>.\n\n🔗 Paste a new link here, or tap an order:",
    ),
    "more_btn": ("➕ {n} nền tảng khác", "➕ {n} more platforms"),
    "all_btn": ("🗂 Chọn nền tảng", "🗂 Platforms"),
    "all": (
        "🗂 <b>Tất cả nền tảng</b>\nBấm để xem giá, hoặc dán link vào đây luôn.",
        "🗂 <b>All platforms</b>\nTap to see prices, or just paste your link.",
    ),
    "how_btn": ("❔ Cách lấy link", "❔ How to get the link"),
    "how": (
        "❔ <b>Cách lấy link{name}</b>\n\n{way}\n\nXong quay lại đây và dán link vào.",
        "❔ <b>How to get the link:{name}</b>\n\n{way}\n\nThen come back and paste it here.",
    ),
    "how_any": (
        "1. Mở đúng bài, video, trang hoặc tài khoản cần gỡ\n2. Trong ứng dụng: bấm Chia sẻ, rồi Sao chép liên kết\n3. Trên trình duyệt: chép địa chỉ ở thanh trên cùng",
        "1. Open the exact post, video, page or account\n2. In an app: tap Share, then Copy link\n3. In a browser: copy the address from the top bar",
    ),
    "how_share": (
        "1. Mở đúng nội dung hoặc tài khoản cần gỡ\n2. Bấm Chia sẻ (hoặc dấu ba chấm)\n3. Chọn Sao chép liên kết",
        "1. Open the exact content or account\n2. Tap Share (or the three dots)\n3. Choose Copy link",
    ),
    "how_hold": (
        "1. Mở kênh hoặc nhóm có nội dung cần gỡ\n2. Nhấn giữ vào tin nhắn hoặc bài đăng\n3. Chọn Sao chép liên kết",
        "1. Open the channel or group\n2. Press and hold the message or post\n3. Choose Copy link",
    ),
    "how_bar": (
        "1. Mở đúng trang hoặc bài viết cần gỡ trên trình duyệt\n2. Bấm vào thanh địa chỉ ở trên cùng\n3. Chép toàn bộ địa chỉ",
        "1. Open the exact page or article in a browser\n2. Tap the address bar at the top\n3. Copy the whole address",
    ),
    "how_serp": (
        "1. Tìm trên Google bằng từ khoá làm hiện kết quả đó\n2. Bấm vào thanh địa chỉ ở trên cùng\n3. Chép toàn bộ địa chỉ trang kết quả",
        "1. Search Google with the words that show the result\n2. Tap the address bar at the top\n3. Copy the whole address of the results page",
    ),
    "human_btn": ("💬 Nhắn người hỗ trợ", "💬 Message a person"),
    "human_ask": (
        "💬 Bạn viết câu hỏi vào đây, người hỗ trợ sẽ trả lời ngay trong bot. Gõ /cancel để bỏ.",
        "💬 Write your question here. A person will reply in this chat. Type /cancel to stop.",
    ),
    "user_say": ("💬 <b>MediaRemover trả lời</b>\n\n{words}", "💬 <b>MediaRemover replied</b>\n\n{words}"),
    "other_link": ("🔗 Dán link khác vào đây nhé. Đơn vừa rồi đã huỷ.", "🔗 Paste the other link here. The previous order was cancelled."),
    "right_btn": ("✅ Đúng rồi, thanh toán", "✅ Correct, pay now"),
    "other_btn": ("🔗 Gửi link khác", "🔗 Use another link"),
    "ask_first_btn": ("💬 Hỏi trước", "💬 Ask first"),
    "pay_head": ("💳 <b>Đơn #{id} · {left}</b>\n{name}", "💳 <b>Order #{id} · {left}</b>\n{name}"),
    "waiting": (
        "🔍 <b>Đang kiểm tra tiền của đơn #{id}</b>\n\nThấy tiền là bot nhắn bạn ngay. Bạn cứ đóng Telegram, không cần chờ ở đây.",
        "🔍 <b>Checking the payment for order #{id}</b>\n\nYou will get a message as soon as it arrives. No need to wait here.",
    ),
    "will_tell": ("\nThấy tiền là bot nhắn bạn ngay.", "\nYou will get a message as soon as it arrives."),
    "send_payout": (
        "\n\n↩️ Nhắn vào đây nơi nhận tiền: ngân hàng, số tài khoản, tên chủ tài khoản.",
        "\n\n↩️ Send your payout details here: bank, account number and name.",
    ),
    "due": ("\n⏱ Dự kiến xong trước <b>{day}</b>", "\n⏱ Expected before <b>{day}</b>"),
    "overdue": ("\n⏱ Đơn này lâu hơn dự kiến, chúng tôi vẫn đang làm.", "\n⏱ This is taking longer than expected. We are still on it."),
    "gone_btn": ("✅ Đã gỡ xong", "✅ It's gone"),
    "back_again_btn": ("⚠️ Nội dung hiện lại", "⚠️ It came back"),
    "thanks": ("🎉 <b>Cảm ơn bạn đã kiểm tra!</b>", "🎉 <b>Thank you for checking!</b>"),
    "rate_ask": ("\n\n⭐ Bạn thấy dịch vụ thế nào?", "\n\n⭐ How was our service?"),
    "ev_ok": ("Bạn xác nhận đã gỡ xong", "You confirmed it is gone"),
    "user_failed": (
        "🚫 <b>Đơn #{id}: chúng tôi không gỡ được link này</b>\nBạn được hoàn đủ <b>{paid}</b>.\n\nNhắn vào đây: ngân hàng, số tài khoản, tên chủ tài khoản (hoặc địa chỉ USDT kèm mạng). Tiền được chuyển trong 12 giờ sau khi bạn gửi.",
        "🚫 <b>Order #{id}: we could not remove this link</b>\nYou get a full refund of <b>{paid}</b>.\n\nSend here: bank, account number and name (or USDT address and network). We pay within 12 hours after you send it.",
    ),
    "warranty": ("\n🛡 Bảo hành: {days}", "\n🛡 Warranty: {days}"),
    "days": ("{n} ngày", "{n} days"),
    "forever": ("vĩnh viễn", "lifetime"),
    "promise": ("\n\n↩️ Không gỡ được thì hoàn 100%.", "\n\n↩️ Full refund if we can't remove it."),
    "until": ("\n🛡 Bảo hành đến <b>{day}</b>", "\n🛡 Warranty until <b>{day}</b>"),
    "until_ever": ("\n🛡 Bảo hành <b>vĩnh viễn</b>", "\n🛡 <b>Lifetime</b> warranty"),
    "if_back": (
        "Nội dung hiện lại trong hạn này thì mở đơn báo lại, chúng tôi làm lại miễn phí.",
        "If it comes back before then, open the order and tell us. We redo it for free.",
    ),
    "wiped": ("(link đã được xoá)", "(link deleted)"),
    "policy_btn": ("📄 Chính sách", "📄 Policy"),
    "policy": (
        "📄 <b>Chính sách</b>\n\n<b>Thanh toán</b>\nGiá hiện ra trước khi bạn trả, không phát sinh thêm. Chúng tôi bắt đầu khi nhận đủ tiền.\n\n<b>Kết quả</b>\nViệc gỡ do nền tảng quyết định, nên chúng tôi không hứa chắc. Không gỡ được thì hoàn 100% trong 12 giờ sau khi bạn gửi nơi nhận tiền.\n\n<b>Bảo hành</b>\nThời hạn ghi trong từng đơn. Nội dung hiện lại trong hạn đó thì chúng tôi làm lại miễn phí.\n\n<b>Dữ liệu</b>\nBot chỉ cần link, không cần mật khẩu hay mã đăng nhập. Link và tin nhắn được xoá 14 ngày sau khi đơn đóng hoặc hết bảo hành.",
        "📄 <b>Policy</b>\n\n<b>Payment</b>\nYou see the price before paying, with no extra fees. We start once the full amount arrives.\n\n<b>Results</b>\nThe platform makes the final decision, so we can't guarantee removal. If we can't remove it, you get a 100% refund within 12 hours after you send your payout details.\n\n<b>Warranty</b>\nThe period is shown on each order. If the content comes back within it, we redo the work for free.\n\n<b>Your data</b>\nWe only need the link, never a password or login code. Links and messages are deleted 14 days after the order closes or the warranty ends.",
    ),
    "wipe_btn": ("🗑 Xoá dữ liệu của tôi", "🗑 Delete my data"),
    "wipe_ask": (
        "Xoá link và tin nhắn của các đơn đã đóng?\n\nKhông lấy lại được, và <b>các đơn đó không còn bảo hành</b>. Đơn chưa trả tiền sẽ bị huỷ. Đơn đang làm vẫn giữ.",
        "Delete the links and messages of your closed orders?\n\nThis can't be undone, and <b>those orders lose their warranty</b>. Unpaid orders are cancelled. Orders in progress are kept.",
    ),
    "wipe_yes": ("Đúng, xoá", "Yes, delete"),
    "wipe_done": ("✅ Đã xoá.", "✅ Deleted."),
    "wipe_left": ("✅ Đã xoá. Còn {n} đơn đang mở được giữ tới khi xong.", "✅ Deleted. {n} open order(s) are kept until finished."),
    "ask_btn": ("💬 Hỏi về đơn này", "💬 Ask about this order"),
    "ask_how": (
        "💬 Bạn viết câu hỏi về đơn #{id} vào đây. Gõ /cancel để bỏ.",
        "💬 Write your question about order #{id} here. Type /cancel to stop.",
    ),
    "ask_sent": ("✅ Đã gửi, bot sẽ báo khi có trả lời.", "✅ Sent. You will be notified when we reply."),
    "ask_many": ("Bạn chờ một chút rồi gửi tiếp nhé.", "Please wait a while before sending again."),
    "too_long": (
        "Tin hơi dài, tối đa {n} ký tự. Bạn viết ngắn lại giúp nhé.",
        "That is too long, the limit is {n} characters. Please shorten it.",
    ),
    "text_only": ("✍️ Phần này chỉ nhận chữ, bạn viết giúp nhé.", "✍️ Text only here, please write your message."),
    "user_reply": ("💬 <b>MediaRemover trả lời đơn #{id}</b>\n\n{words}", "💬 <b>MediaRemover replied on order #{id}</b>\n\n{words}"),
    "answer_btn": ("↩️ Trả lời", "↩️ Reply"),
    "view_btn": ("🧾 Xem đơn", "🧾 View order"),
    "pay_btn": ("💳 Trả tiền", "💳 Pay"),
    "user_update": ("🔔 <b>Cập nhật đơn #{id}</b>\n\n{words}", "🔔 <b>Update on order #{id}</b>\n\n{words}"),
    "check_btn": ("🔗 Mở link kiểm tra", "🔗 Open the link to check"),
    "again_btn": ("⚠️ Vẫn còn thấy", "⚠️ Still visible"),
    "again_sent": (
        "Đã báo lại đơn #{id}. Chúng tôi kiểm tra và trả lời bạn trong 24 giờ.",
        "Reported for order #{id}. We will check and reply within 24 hours.",
    ),
    "user_rate": ("⭐ Bạn thấy đơn #{id} thế nào?", "⭐ How was order #{id}?"),
    "rate_thanks": ("{stars}\nCảm ơn bạn! Muốn góp ý thêm thì viết vào đây.", "{stars}\nThank you! You can write a comment here."),
    "rate_sent": ("Cảm ơn bạn đã góp ý.", "Thank you for your comment."),
    "skip": ("Bỏ qua", "Skip"),
    "user_remind": (
        "⏳ Đơn #{id} vẫn đang chờ thanh toán.\n\n{name}\n💰 <b>{price}</b>",
        "⏳ Order #{id} is still awaiting payment.\n\n{name}\n💰 <b>{price}</b>",
    ),
    "mute_btn": ("🔕 Đừng nhắc nữa", "🔕 Stop reminders"),
    "unmute_btn": ("🔔 Bật lại", "🔔 Turn back on"),
    "muted": ("🔕 Bot sẽ không nhắc đơn chưa trả nữa.", "🔕 You will no longer get payment reminders."),
    "unmuted": ("🔔 Đã bật lại lời nhắc.", "🔔 Reminders are on again."),
    "ev_new": ("Đã nhận đủ tiền", "Payment received"),
    "ev_doing": ("Bắt đầu xử lý", "Work started"),
    "ev_done": ("Hoàn tất", "Completed"),
    "ev_refund": ("Chuyển sang hoàn tiền", "Refund started"),
    "ev_refunded": ("Đã hoàn tiền", "Refunded"),
    "support_text": (
        "💬 <b>Hỗ trợ</b>\nCần hỏi về một đơn thì mở đơn đó và bấm “Hỏi về đơn này”. Việc khác thì nhắn ở đây.",
        "💬 <b>Support</b>\nFor an order, open it and tap “Ask about this order”. For anything else, message us here.",
    ),
    "site_btn": ("🌐 Website", "🌐 Website"),
    "contact_btn": ("💬 Liên hệ hỗ trợ", "💬 Contact support"),
    "home_btn": ("🏠 Trang chính", "🏠 Home"),
    "drop_btn": ("🗑 Huỷ đơn", "🗑 Cancel order"),
    "steps": ("\n\n{a} Thanh toán  ›  {b} Xử lý  ›  {c} Hoàn tất", "\n\n{a} Payment  ›  {b} Processing  ›  {c} Completed"),
    "send": ("🔗 Gửi link mới", "🔗 New link"),
    "mine": ("📦 Đơn của tôi", "📦 My orders"),
    "lang": ("🌐 Ngôn ngữ", "🌐 Language"),
    "closed": ("Bot đang cập nhật bảng giá, bạn quay lại sau nhé.", "Our price list is being updated. Please come back later."),
    "choose": (
        "<b>{platform}</b>\nDán link vào đây là bot tự nhận ra loại, hoặc bấm loại cần gỡ:",
        "<b>{platform}</b>\nPaste your link and the bot finds its type, or choose what to remove:",
    ),
    "ask_link": (
        "<b>{name}</b>\n\n💰 Giá: <b>{price}</b>{eta}\n\n🔗 Gửi link cần gỡ vào đây.",
        "<b>{name}</b>\n\n💰 Price: <b>{price}</b>{eta}\n\n🔗 Send the link here.",
    ),
    "eta": ("\n⏱ Dự kiến: {eta}", "\n⏱ Estimated: {eta}"),
    "back": ("‹ Quay lại", "‹ Back"),
    "no_link": (
        "🔗 Bot chưa thấy link. Bot cần link để báo giá, bạn đang cần gì?",
        "🔗 I can't see a link. I need one to show the price. What do you need?",
    ),
    "one": (
        "🔗 Bot thấy {n} link, mỗi link là một đơn. Bạn làm link nào trước?",
        "🔗 I found {n} links. Each one is a separate order. Which one first?",
    ),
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
        "⚠️ Link này là <b>{real}</b>, không phải {chosen}, nên giá là <b>{price}</b>.",
        "⚠️ This link is <b>{real}</b>, not {chosen}, so the price is <b>{price}</b>.",
    ),
    "which": ("🤔 Link này trên <b>{platform}</b> là gì?", "🤔 What is this link on <b>{platform}</b>?"),
    "order": (
        "🧾 <b>Đơn #{id}</b>\n\n{name}\n🔗 {link}\n💰 Giá: <b>{price}</b>",
        "🧾 <b>Order #{id}</b>\n\n{name}\n🔗 {link}\n💰 Price: <b>{price}</b>",
    ),
    "paid_part": ("\n✅ Đã trả {paid} trên {price}", "\n✅ Paid {paid} of {price}"),
    "state": ("\n\nTrạng thái: <b>{state}</b>", "\n\nStatus: <b>{state}</b>"),
    "bank_btn": ("🏦 Trả bằng chuyển khoản", "🏦 Pay by bank transfer"),
    "usdt_btn": ("💵 Trả bằng USDT", "💵 Pay with USDT"),
    "bank": (
        "\n\nQuét mã QR, hoặc chuyển tay:\n\n{bank}\nSố tài khoản: <code>{no}</code>\nTên: {owner}\nSố tiền: <b>{left}</b>\nNội dung: <code>{code}</code>\n\nGiữ đúng số tiền và nội dung.",
        "\n\nScan the QR code, or transfer by hand:\n\n{bank}\nAccount: <code>{no}</code>\nName: {owner}\nAmount: <b>{left}</b>\nTransfer note: <code>{code}</code>\n\nKeep the amount and note exactly as shown.",
    ),
    "auto": (" Tiền vào là bot tự báo.", " You will be notified once it arrives."),
    "usdt": (
        "\n\nMạng: <b>{network}</b>\nĐịa chỉ: <code>{address}</code>\nSố tiền: <code>{usdt}</code> USDT\n\nBot phải nhận đúng số này. Chuyển xong bấm nút bên dưới.",
        "\n\nNetwork: <b>{network}</b>\nAddress: <code>{address}</code>\nAmount: <code>{usdt}</code> USDT\n\nThis exact amount must arrive. Press the button after sending.",
    ),
    "claim_btn": ("✅ Tôi đã chuyển", "✅ I have paid"),
    "claimed": ("Đang kiểm tra tiền", "Checking payment"),
    "retype_btn": ("🔁 Chọn lại dạng", "🔁 Change type"),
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
    "user_doing": (
        "🔧 <b>Đơn #{id} đang được xử lý.</b>{due}\n\nCó tin mới là bot nhắn bạn.",
        "🔧 <b>Order #{id} is in progress.</b>{due}\n\nYou will get a message with any news.",
    ),
    "user_done": (
        "🎉 <b>Đơn #{id} đã xong</b>\n{name}\n\nBạn mở lại link để tự kiểm tra nhé.{warranty}",
        "🎉 <b>Order #{id} is complete</b>\n{name}\n\nPlease open the link to check for yourself.{warranty}",
    ),
    "user_more": (
        "Link của đơn #{id} thật ra là <b>{name}</b>, giá {price}. Bạn đã trả {paid}, cần trả thêm <b>{left}</b>.",
        "The link in order #{id} is actually <b>{name}</b>, priced at {price}. You paid {paid}; <b>{left}</b> remains.",
    ),
    "user_refund": (
        "Đơn #{id} sẽ được hoàn {paid}. Nhắn vào đây nơi nhận tiền, chúng tôi chuyển trong 12 giờ: tên ngân hàng, số tài khoản, tên chủ tài khoản (hoặc địa chỉ USDT kèm mạng).",
        "Order #{id} will be refunded {paid}. Send your payout details here and we will pay within 12 hours: bank, account number and name (or USDT address and network).",
    ),
    "user_refunded": ("Đã hoàn {paid} của đơn #{id}.", "{paid} for order #{id} has been refunded."),
    "guide": (
        "<b>Cách dùng</b>\n1. Dán link cần gỡ vào đây.\n2. Bot báo giá, bạn chọn cách trả tiền.\n3. Nhận đủ tiền, chúng tôi bắt đầu xử lý và báo bạn khi xong.\n\n"
        "/don đơn của tôi\n/chinhsach hoàn tiền, bảo hành, dữ liệu\n/search tìm đơn\n/profile tài khoản\n/support liên hệ hỗ trợ\n/feedback gửi góp ý\n/ngonngu đổi ngôn ngữ\n/cancel bỏ bước đang làm",
        "<b>How it works</b>\n1. Paste the link you want removed.\n2. See the price and choose how to pay.\n3. Once paid, we start and tell you when it is done.\n\n"
        "/orders my orders\n/policy refunds, warranty, data\n/search find an order\n/profile account\n/support contact us\n/feedback send feedback\n/language change language\n/cancel cancel this step",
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
    "feedback_done": ("✅ Đã gửi, người hỗ trợ sẽ trả lời ngay trong bot.", "✅ Sent. A person will reply in this chat."),
    "feedback_wait": ("Bạn chờ một chút rồi gửi tiếp nhé.", "Please wait a moment before sending again."),
    "support": ("\nHỗ trợ: {who}", "\nSupport: {who}"),
}
# Câu cập nhật có sẵn. Chỉ thêm vào cuối: đơn cũ lưu số thứ tự của câu.
UPDATES = [
    ("Đã gửi yêu cầu, chờ nền tảng trả lời", "Request sent, waiting for the platform to respond"),
    ("Cần thêm thời gian, vẫn đang xử lý", "More time is needed, we are still working on it"),
    ("Cần bạn gửi thêm thông tin", "We need more information from you"),
]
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


def due(text, start):
    """Hạn cuối của '2-14 ngày', '1-72 giờ', '3 ngày làm việc' tính từ `start`; None nếu không đọc được."""
    numbers = re.findall(r"\d+", text)
    hours = {"giờ": 1, "ngày": 24, "tuần": 168}
    unit = next((u for u in hours if u in text.lower()), None)
    if not numbers or not unit or int(numbers[-1]) > 1000:
        return None
    left, end = int(numbers[-1]), start
    if "ngày làm việc" not in text.lower():
        return start + left * hours[unit] * 3600
    while left:
        end += 86400
        left -= time.gmtime(end + 7 * 3600).tm_wday < 5
    return end


def warranty(lang, days):
    return t(lang, "warranty", days=t(lang, "forever") if days >= FOREVER else t(lang, "days", n=days)) if days else ""


def warranty_until(lang, order):
    """Hạn bảo hành của đơn đã xong."""
    if not order.until:
        return ""
    if order.days >= FOREVER:
        return t(lang, "until_ever")
    return t(lang, "until", day=time.strftime("%d/%m/%Y", time.gmtime(order.until + 7 * 3600)))
