"""Chữ khách nhìn thấy: (tiếng Việt, tiếng Anh); năm thứ tiếng còn lại ở lang/. Chữ của admin viết thẳng trong bot.py."""

import re
import time

from .catalog import FOREVER
from .lang import MORE

# Đúng các ngôn ngữ của website, cùng mã và cùng thứ tự.
LANGS = {"en": "English", "zh": "中文", "vi": "Tiếng Việt", "ja": "日本語", "fr": "Français", "ar": "العربية", "km": "ភាសាខ្មែរ"}
FLAGS = {"en": "🇬🇧", "zh": "🇨🇳", "vi": "🇻🇳", "ja": "🇯🇵", "fr": "🇫🇷", "ar": "🇸🇦", "km": "🇰🇭"}
IN_VIETNAMESE = {"en": "Anh", "zh": "Trung", "vi": "Việt", "ja": "Nhật", "fr": "Pháp", "ar": "Ả Rập", "km": "Khmer"}
T = {
    "got_link": ("📨 <b>Đã nhận link, đơn #{id}</b>\n🔗 {link}", "📨 <b>Link received, order #{id}</b>\n🔗 {link}"),
    "talk_here": (
        "Chúng tôi xem link rồi gửi giá cho bạn, thường trong 30 phút. Có thắc mắc thì nhắn thẳng admin.",
        "We will review it and send you a price, usually within 30 minutes. Any questions? Message the admin.",
    ),
    "no_btn": ("✖️ Không làm", "✖️ No, thanks"),
    "user_reply": ("💬 <b>Đơn #{id}</b>\n\n{words}", "💬 <b>Order #{id}</b>\n\n{words}"),
    "offer": ("💰 <b>Đơn #{id}: giá {price}</b>\n\n🔗 {link}", "💰 <b>Order #{id}: {price}</b>\n\n🔗 {link}"),
    "user_remind": (
        "⏳ <b>Đơn #{id} đang chờ bạn quyết định: {price}</b>\n\n🔗 {link}",
        "⏳ <b>Order #{id} is waiting for your decision: {price}</b>\n\n🔗 {link}",
    ),
    "takes": ("⏱ {eta}", "⏱ {eta}"),
    "stars_btn": ("⭐ {n} sao", "⭐ {n} Stars"),
    "user_denied": (
        "Chúng tôi không nhận làm đơn #{id}, đơn đã đóng. Bạn không phải trả khoản nào.",
        "We can't take on order #{id}, so it is now closed. You have not been charged.",
    ),
    "user_checking": (
        "💰 <b>Tiền đơn #{id} đã vào: {paid}</b>\n\nAdmin đang xác nhận. Xong là đơn được xử lý và bot nhắn bạn ngay.",
        "💰 <b>Payment for order #{id} has arrived: {paid}</b>\n\nThe admin is confirming it. Work starts right after, and the bot will message you.",
    ),
    "user_paid": (
        "✅ <b>Đơn #{id} đã được xác nhận</b>, chúng tôi bắt đầu xử lý.{due}\n\nCó tin mới là bot nhắn bạn.",
        "✅ <b>Order #{id} is confirmed</b>. We have started working on it.{due}\n\nYou will get a message with any news.",
    ),
    "price": ("\n💰 Giá: <b>{price}</b>", "\n💰 Price: <b>{price}</b>"),
    "payout_bank": (
        "Bạn nhắn thẳng admin bằng nút bên dưới để nhận lại tiền.",
        "Message the admin with the button below to get your money back.",
    ),
    "payout_stars": (
        "Sao sẽ trả thẳng về tài khoản Telegram của bạn trong 12 giờ, bạn không cần làm gì.",
        "Your Stars will be returned to your Telegram account within 12 hours. Nothing else is needed.",
    ),
    "stars_coming": (
        "\n\n↩️ Sao sẽ trả thẳng về tài khoản Telegram của bạn.",
        "\n\n↩️ Your Stars will be returned straight to your Telegram account.",
    ),
    "stars_back": (
        "↩️ Đơn #{id} không cần khoản này nữa, nên bot trả lại {n} sao cho bạn.",
        "↩️ Order #{id} no longer needs this payment, so your {n} Stars are being returned.",
    ),
    "stars_old": (
        "Đơn này đã đổi hoặc đã trả tiền. Bạn mở lại đơn trong bot nhé.",
        "This order has changed or is already paid. Please open it again in the bot.",
    ),
    "stars_refused": (
        "⚠️ Telegram không nhận hoá đơn {n} sao. Bạn chọn cách trả khác giúp nhé.",
        "⚠️ Telegram did not accept an invoice of {n} Stars. Please choose another way to pay.",
    ),
    "stars_what": (
        "{name} · {price}. Không gỡ được thì trả lại đủ sao.",
        "{name} · {price}. All Stars are returned if we can't remove it.",
    ),
    "stars_title": ("MediaRemover đơn #{id}", "MediaRemover order #{id}"),
    "stars_pay": ("Trả {n} ⭐", "Pay {n} ⭐"),
    "other_way_btn": ("‹ Cách trả khác", "‹ Other ways to pay"),
    "left": ("\n💰 Còn thiếu <b>{left}</b>", "\n💰 Remaining: <b>{left}</b>"),
    "sure_drop": (
        "<b>Không làm đơn #{id}?</b>\n\nĐơn giá {price} sẽ đóng lại. Bạn không phải trả khoản nào.",
        "<b>Close order #{id}?</b>\n\nThe {price} order will be closed. You will not be charged.",
    ),
    "yes_drop": ("✖️ Đúng, không làm", "✖️ Yes, close it"),
    "covered": (
        "🛡 <b>Link này thuộc đơn #{id}, còn bảo hành đến {day}</b>\n\nNội dung hiện lại thì bấm nút dưới, chúng tôi làm lại miễn phí.",
        "🛡 <b>This link belongs to order #{id}, under warranty until {day}</b>\n\nIf it came back, tap below and we will redo it for free.",
    ),
    "covered_ever": (
        "🛡 <b>Link này thuộc đơn #{id}, bảo hành vĩnh viễn</b>\n\nNội dung hiện lại thì bấm nút dưới, chúng tôi làm lại miễn phí.",
        "🛡 <b>This link belongs to order #{id}, with a lifetime warranty</b>\n\nIf it came back, tap below and we will redo it for free.",
    ),
    "no_photo": (
        "🖼 Bot chưa nhận ảnh. Bạn dán link cần gỡ vào đây, hoặc gửi ảnh thẳng cho admin nhé.",
        "🖼 I can't read photos yet. Paste the link you want removed, or send the photo to the admin.",
    ),
    "too_many_links": (
        "Mỗi tin nhận tối đa {n} link, phần còn lại bạn gửi thêm nhé.",
        "Up to {n} links per message. Please send the rest separately.",
    ),
    "some_general": (
        "{n} link là trang chung, bạn mở đúng nội dung cần gỡ rồi chép lại giúp nhé.",
        "{n} link(s) lead to a general page. Please open the exact content and copy its link.",
    ),
    "got_many": (
        "📨 <b>Đã nhận {n} link.</b> Mỗi link là một đơn, có giá riêng.",
        "📨 <b>{n} links received.</b> Each one is its own order with its own price.",
    ),
    "other": ("🔗 Trang khác", "🔗 Other site"),
    "home": (
        "👋 Chào <b>{name}</b>, đây là <b>MediaRemover</b>.\n\n🔗 <b>Dán link cần gỡ vào đây</b>. Chúng tôi xem và báo giá cho bạn ngay trong bot.\n\n💰 Mỗi link có một mức giá cố định, bạn chỉ thanh toán khi đã đồng ý.\n\n🔒 Bot chỉ cần link, đừng gửi mật khẩu hay mã đăng nhập.",
        "👋 Hi <b>{name}</b>, this is <b>MediaRemover</b>.\n\n🔗 <b>Paste the link you want removed</b>. We will review it and send you a price right here.\n\n💰 Each link has one fixed price, and you only pay once you agree.\n\n🔒 Only the link is needed. Never send a password or login code.",
    ),
    "home_back": (
        "👋 Chào lại <b>{name}</b>! Bạn có <b>{n}</b> đơn đang mở.\n\n🔗 Dán link mới vào đây, hoặc bấm vào đơn để xem:",
        "👋 Welcome back, <b>{name}</b>! Open orders: <b>{n}</b>.\n\n🔗 Paste a new link here, or tap an order:",
    ),
    "more_btn": ("➕ {n} nền tảng khác", "➕ {n} more platforms"),
    "all_btn": ("🗂 Chọn nền tảng", "🗂 Platforms"),
    "all": (
        "🗂 <b>Tất cả nền tảng</b>\nBấm để xem cách lấy link, hoặc dán link vào đây luôn.",
        "🗂 <b>All platforms</b>\nTap to see how to get the link, or just paste it here.",
    ),
    "how_btn": ("❔ Cách lấy link", "❔ How to get the link"),
    "how": (
        "❔ <b>Cách lấy link{name}</b>\n\n{way}\n\nXong quay lại đây và dán link vào.",
        "❔ <b>How to get the link:{name}</b>\n\n{way}\n\nThen come back and paste it here.",
    ),
    "from_web": (
        "👋 Chào <b>{name}</b>, đây là <b>MediaRemover</b>.\n\n🔗 <b>Dán link {platform} cần gỡ vào đây</b>. Chúng tôi xem và báo giá cho bạn ngay trong bot.\n\n💰 Mỗi link có một mức giá cố định, bạn chỉ thanh toán khi đã đồng ý.\n\n❔ <b>Cách lấy link</b>\n{way}\n\n🔒 Đừng gửi mật khẩu hay mã đăng nhập.",
        "👋 Hi <b>{name}</b>, this is <b>MediaRemover</b>.\n\n🔗 <b>Paste the {platform} link you want removed</b>. We will review it and send you a price right here.\n\n💰 Each link has one fixed price, and you only pay once you agree.\n\n❔ <b>How to get the link</b>\n{way}\n\n🔒 Never send a password or login code.",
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
    "user_say": ("💬 <b>MediaRemover trả lời</b>\n\n{words}", "💬 <b>MediaRemover replied</b>\n\n{words}"),
    "pay_head": ("💳 <b>Đơn #{id} · {left}</b>\n{name}", "💳 <b>Order #{id} · {left}</b>\n{name}"),
    "waiting": (
        "🔍 <b>Đang kiểm tra tiền của đơn #{id}</b>\n\nThấy tiền là bot nhắn bạn ngay. Bạn cứ đóng Telegram, không cần chờ ở đây.",
        "🔍 <b>Checking the payment for order #{id}</b>\n\nYou will get a message as soon as it arrives. No need to wait here.",
    ),
    "will_tell": ("\nThấy tiền là bot nhắn bạn ngay.", "\nYou will get a message as soon as it arrives."),
    "send_payout": (
        "\n\n↩️ Bạn nhắn thẳng admin bằng nút bên dưới để nhận lại tiền.",
        "\n\n↩️ Message the admin with the button below to get your money back.",
    ),
    "refund_btn": ("💬 Nhắn admin để nhận tiền", "💬 Message the admin"),
    "refund_words": ("Đơn #{id}: tôi cần hoàn {paid}", "Order #{id}: I need a refund of {paid}"),
    "due": ("\n⏱ Dự kiến xong trước <b>{day}</b>", "\n⏱ Expected before <b>{day}</b>"),
    "overdue": ("\n⏱ Đơn này lâu hơn dự kiến, chúng tôi vẫn đang làm.", "\n⏱ This is taking longer than expected. We are still on it."),
    "gone_btn": ("✅ Đã gỡ xong", "✅ It's gone"),
    "back_again_btn": ("⚠️ Nội dung hiện lại", "⚠️ It came back"),
    "thanks": ("🎉 <b>Cảm ơn bạn đã kiểm tra!</b>", "🎉 <b>Thank you for checking!</b>"),
    "rate_ask": ("\n\n⭐ Bạn thấy dịch vụ thế nào?", "\n\n⭐ How was our service?"),
    "ev_ok": ("Bạn xác nhận đã gỡ xong", "You confirmed it is gone"),
    "user_failed": (
        "🚫 <b>Đơn #{id}: chúng tôi không gỡ được link này</b>\nBạn được hoàn đủ <b>{paid}</b>.\n\n{payout}",
        "🚫 <b>Order #{id}: we could not remove this link</b>\nYou get a full refund of <b>{paid}</b>.\n\n{payout}",
    ),
    "warranty": ("\n🛡 Bảo hành: {days}", "\n🛡 Warranty: {days}"),
    "days": ("{n} ngày", "{n} days"),
    "forever": ("vĩnh viễn", "lifetime"),
    "promise": ("\n↩️ Không gỡ được thì hoàn 100%.", "\n↩️ Full refund if we can't remove it."),
    "until": ("\n🛡 Bảo hành đến <b>{day}</b>", "\n🛡 Warranty until <b>{day}</b>"),
    "until_ever": ("\n🛡 Bảo hành <b>vĩnh viễn</b>", "\n🛡 <b>Lifetime</b> warranty"),
    "if_back": (
        "Nội dung hiện lại trong hạn này thì mở đơn báo lại, chúng tôi làm lại miễn phí.",
        "If it comes back before then, open the order and tell us. We redo it for free.",
    ),
    "wiped": ("(link đã được xoá)", "(link deleted)"),
    "policy": (
        "📄 <b>Chính sách</b>\n\n<b>Thanh toán</b>\nMỗi link có một giá cố định, không trả giá. Bạn đồng ý thì mới trả, không phát sinh thêm. Chúng tôi bắt đầu khi nhận đủ tiền.\n\n<b>Kết quả</b>\nViệc gỡ do nền tảng quyết định, nên chúng tôi không hứa chắc. Không gỡ được thì hoàn 100%. Cần hoàn tiền, bạn nhắn thẳng admin để được giải quyết.\n\n<b>Bảo hành</b>\nThời hạn ghi trong từng đơn. Nội dung hiện lại trong hạn đó thì chúng tôi làm lại miễn phí.\n\n<b>Dữ liệu</b>\nBot chỉ cần link, không cần mật khẩu hay mã đăng nhập. Link và tin nhắn được xoá 14 ngày sau khi đơn đóng hoặc hết bảo hành, bản sao lưu giữ thêm tối đa 7 ngày.",
        "📄 <b>Policy</b>\n\n<b>Payment</b>\nEach link gets its own fixed price, which is not negotiable. You pay only if you agree, with no extra fees. We start once the full amount arrives.\n\n<b>Results</b>\nThe platform makes the final decision, so we can't guarantee removal. If we can't remove it, you get a 100% refund. For any refund, message the admin directly.\n\n<b>Warranty</b>\nThe period is shown on each order. If the content comes back within it, we redo the work for free.\n\n<b>Your data</b>\nWe only need the link, never a password or login code. Links and messages are deleted 14 days after the order closes or the warranty ends. Backups are kept for up to 7 more days.",
    ),
    "wipe_btn": ("🗑 Xoá dữ liệu của tôi", "🗑 Delete my data"),
    "wipe_ask": (
        "Xoá link và tin nhắn của các đơn đã đóng?\n\nKhông lấy lại được, và <b>các đơn đó không còn bảo hành</b>. Đơn chưa trả tiền sẽ bị huỷ. Đơn đang làm vẫn giữ.",
        "Delete the links and messages of your closed orders?\n\nThis can't be undone, and <b>those orders lose their warranty</b>. Unpaid orders are cancelled. Orders in progress are kept.",
    ),
    "wipe_yes": ("Đúng, xoá", "Yes, delete"),
    "wipe_done": ("✅ Đã xoá.", "✅ Deleted."),
    "wipe_left": ("✅ Đã xoá. Còn {n} đơn đang mở được giữ tới khi xong.", "✅ Deleted. {n} open order(s) are kept until finished."),
    "stars_late": (
        "⭐ Telegram đã trừ sao, bot đang ghi vào đơn #{id}. Bạn không cần trả lại.",
        "⭐ Telegram took the Stars and we are adding them to order #{id}. Please don't pay again.",
    ),
    "too_long": (
        "Tin hơi dài, tối đa {n} ký tự. Bạn viết ngắn lại giúp nhé.",
        "That is too long, the limit is {n} characters. Please shorten it.",
    ),
    "text_only": ("✍️ Phần này chỉ nhận chữ, bạn viết giúp nhé.", "✍️ Text only here, please write your message."),
    "view_btn": ("🧾 Xem đơn", "🧾 View order"),
    "pay_btn": ("💳 Trả tiền", "💳 Pay"),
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
    "mute_btn": ("🔕 Đừng nhắc nữa", "🔕 Stop reminders"),
    "unmute_btn": ("🔔 Bật lại", "🔔 Turn back on"),
    "muted": ("🔕 Bot sẽ không nhắc đơn chưa trả nữa.", "🔕 You will no longer get payment reminders."),
    "unmuted": ("🔔 Đã bật lại lời nhắc.", "🔔 Reminders are on again."),
    "ev_new": ("Đã nhận đủ tiền", "Payment received"),
    "ev_check": ("Tiền đã vào, chờ xác nhận", "Payment arrived, being confirmed"),
    "ev_doing": ("Bắt đầu xử lý", "Work started"),
    "ev_done": ("Hoàn tất", "Completed"),
    "ev_refund": ("Chuyển sang hoàn tiền", "Refund started"),
    "ev_refunded": ("Đã hoàn tiền", "Refunded"),
    "support_text": (
        "💬 <b>Cần hỗ trợ?</b>\nBấm nút bên dưới để nhắn thẳng admin.",
        "💬 <b>Need help?</b>\nTap the button below to message the admin directly.",
    ),
    "ask_words": ("Đơn #{id}: ", "Order #{id}: "),
    "site_btn": ("🌐 Website", "🌐 Website"),
    "contact_btn": ("💬 Nhắn admin", "💬 Message admin"),
    "home_btn": ("🏠 Trang chính", "🏠 Home"),
    "drop_btn": ("🗑 Huỷ đơn", "🗑 Cancel order"),
    "steps": ("\n\n{a} Thanh toán  ›  {b} Xử lý  ›  {c} Hoàn tất", "\n\n{a} Payment  ›  {b} Processing  ›  {c} Completed"),
    "send": ("🔗 Gửi link mới", "🔗 New link"),
    "mine": ("📦 Đơn của tôi", "📦 My orders"),
    "lang": ("🌐 Ngôn ngữ", "🌐 Language"),
    "back": ("‹ Quay lại", "‹ Back"),
    "no_link": (
        "🔗 Bot chỉ nhận link. Dán link cần gỡ vào là chúng tôi gửi giá. Có thắc mắc thì nhắn thẳng admin.",
        "🔗 I only take links. Paste the one you want removed to get a price. Any questions? Message the admin.",
    ),
    "general": (
        "Đây là trang chung, không phải nội dung cụ thể. Bạn mở đúng nội dung cần gỡ rồi chép link.",
        "This is a general page. Open the exact content and copy its link.",
    ),
    "many": ("Bạn tạo hơi nhiều đơn rồi. Thử lại sau một giờ nhé.", "Too many orders. Please try again in an hour."),
    "exists": ("Link này đã có đơn.", "You already have an order for this link."),
    "order": ("🧾 <b>Đơn #{id}</b>\n\n{name}\n🔗 {link}", "🧾 <b>Order #{id}</b>\n\n{name}\n🔗 {link}"),
    "paid_part": ("\n✅ Đã trả {paid} trên {price}", "\n✅ Paid {paid} of {price}"),
    "state": ("\n\nTrạng thái: <b>{state}</b>", "\n\nStatus: <b>{state}</b>"),
    "bank_btn": ("🏦 Chuyển khoản QR", "🏦 Bank transfer (QR)"),
    "paypal_btn": ("🅿️ PayPal", "🅿️ PayPal"),
    "paypal": (
        "\n\nSố tiền: <b>{usd} USD</b>\n\nBấm nút dưới để trả trên trang PayPal. Trả xong là bot tự báo. Trang này dùng được trong 6 giờ.",
        "\n\nAmount: <b>{usd} USD</b>\n\nTap the button below to pay on PayPal. The bot will message you once it is paid. The page works for 6 hours.",
    ),
    "paypal_open": ("🅿️ Trả {usd} USD trên PayPal", "🅿️ Pay {usd} USD with PayPal"),
    "paypal_down": (
        "⚠️ PayPal tạm thời chưa dùng được. Bạn thử lại sau ít phút, hoặc chọn cách khác.",
        "⚠️ PayPal is not available right now. Please try again in a few minutes or choose another way.",
    ),
    "usdt_down": (
        "⚠️ USDT tạm thời chưa dùng được. Bạn thử lại sau ít phút, hoặc chọn cách khác.",
        "⚠️ USDT is not available right now. Please try again in a few minutes or choose another way.",
    ),
    "usdt_btn": ("💵 USDT", "💵 USDT"),
    "bank": (
        "\n\nQuét mã QR, hoặc chuyển tay:\n\n{bank}\nSố tài khoản: <code>{no}</code>\nTên: {owner}\nSố tiền: <b>{left}</b>\nNội dung: <code>{code}</code>\n\nGiữ đúng số tiền và nội dung.",
        "\n\nScan the QR code, or transfer by hand:\n\n{bank}\nAccount: <code>{no}</code>\nName: {owner}\nAmount: <b>{left}</b>\nTransfer note: <code>{code}</code>\n\nKeep the amount and note exactly as shown.",
    ),
    "auto": (" Tiền vào là bot tự báo.", " You will be notified once it arrives."),
    "usdt": (
        "\n\nMạng: <b>{network}</b>\nĐịa chỉ: <code>{address}</code>\nSố tiền: <code>{usdt}</code> USDT\n\nVí phải nhận đúng số này, tính cả số lẻ, nên phí mạng bạn trả thêm. Chuyển trong 24 giờ, xong bấm nút bên dưới.",
        "\n\nNetwork: <b>{network}</b>\nAddress: <code>{address}</code>\nAmount: <code>{usdt}</code> USDT\n\nThis exact amount must arrive, including the decimals, so add the network fee on top. Send it within 24 hours, then press the button below.",
    ),
    "claim_btn": ("✅ Tôi đã chuyển", "✅ I have paid"),
    "claimed": ("Đang kiểm tra tiền", "Checking payment"),
    "stop_btn": ("↩️ Không làm nữa, hoàn tiền", "↩️ Cancel and refund"),
    "sure_stop": ("Dừng đơn #{id} và hoàn lại {paid}?", "Cancel order #{id} and refund {paid}?"),
    "yes_stop": ("Đúng, hoàn tiền", "Yes, refund"),
    "none": ("📦 Bạn chưa có đơn nào.\nGửi một link để bắt đầu.", "📦 You have no orders yet.\nSend a link to start."),
    "list": ("📦 <b>Đơn của bạn</b>\nBấm vào đơn để xem chi tiết.", "📦 <b>Your orders</b>\nTap an order for details."),
    "old": ("Nút này đã cũ, đơn đã thay đổi.", "This button is out of date."),
    "error": ("Có lỗi, bạn thử lại nhé.", "Something went wrong. Please try again."),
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
    "user_refund": ("↩️ Đơn #{id} sẽ được hoàn <b>{paid}</b>.\n\n{payout}", "↩️ Order #{id} will be refunded <b>{paid}</b>.\n\n{payout}"),
    "user_refunded": ("Đã hoàn {paid} của đơn #{id}.", "{paid} for order #{id} has been refunded."),
    "guide": (
        "<b>Cách dùng</b>\n1. Dán link cần gỡ vào đây.\n2. Chúng tôi xem link và gửi bạn một giá cố định.\n3. Đồng ý thì trả tiền, chúng tôi làm và báo khi xong. Không đồng ý thì bấm “Không làm”.\n\n"
        "/don đơn của tôi\n/chinhsach hoàn tiền, bảo hành, dữ liệu\n/lienhe nhắn admin\n/ngonngu đổi ngôn ngữ\n\nGõ số đơn, ví dụ <code>1001</code>, để mở đơn đó.",
        "<b>How it works</b>\n1. Paste the link you want removed.\n2. We review it and send you a fixed price.\n3. If you agree, pay and we start, then tell you when it is done. If not, tap “No, thanks”.\n\n"
        "/orders my orders\n/policy refunds, warranty, data\n/contact message the admin\n/language change language\n\nType an order number, for example <code>1001</code>, to open that order.",
    ),
    "profile": (
        "👤 <b>{name}</b>\nID: <code>{id}</code>\n\n📦 Đơn đã đặt: {orders}\n⏳ Đang mở: {open}\n✅ Đã xong: {done}",
        "👤 <b>{name}</b>\nID: <code>{id}</code>\n\n📦 Orders: {orders}\n⏳ Open: {open}\n✅ Completed: {done}",
    ),
    "search_how": (
        "🔎 Gõ số đơn vào đây, ví dụ <code>1001</code>. Tìm theo link: <code>/search facebook.com</code>",
        "🔎 Type an order number, for example <code>1001</code>. To search by link: <code>/search facebook.com</code>",
    ),
    "found": ("Tìm thấy:", "Found:"),
    "not_found": ("Không tìm thấy đơn nào.", "No matching orders."),
    "not_yours": (
        "🔎 Bạn không có đơn nào mang số này. Xem lại trong danh sách đơn nhé.",
        "🔎 None of your orders has this number. Please check your order list.",
    ),
    "cancel_how": (
        "✋ <b>Bạn muốn huỷ đơn?</b>\n\nBấm vào đơn bên dưới, rồi bấm “Huỷ đơn” hoặc “Không làm”. Đơn đã trả tiền thì nhắn thẳng admin.",
        "✋ <b>Want to cancel an order?</b>\n\nTap the order below, then tap “Cancel order” or “No, thanks”. If you have already paid, message the admin.",
    ),
    "cancel_none": (
        "Bạn không có đơn nào đang mở để huỷ.",
        "You have no open orders to cancel.",
    ),
    "support": ("\nHỗ trợ: {who}", "\nSupport: {who}"),
}
STATES = {
    "quote": ("Chờ báo giá", "Awaiting price"),
    "wait": ("Đã có giá, chờ khách", "Price ready"),
    "more": ("Chờ trả thêm", "Extra payment needed"),
    "check": ("Đã trả, chờ xác nhận", "Paid, being confirmed"),
    "doing": ("Đang làm", "In progress"),
    "done": ("Hoàn thành", "Completed"),
    "refund": ("Chờ hoàn tiền", "Refund pending"),
    "refunded": ("Đã hoàn tiền", "Refunded"),
    "cancel": ("Đã huỷ", "Cancelled"),
}
ICON = {
    "quote": "📨",
    "wait": "⏳",
    "more": "➕",
    "check": "💰",
    "doing": "🔧",
    "done": "✅",
    "refund": "💸",
    "refunded": "↩️",
    "cancel": "✖️",
}
# Hiện trước khi khách bấm Start, và ở trang thông tin của bot.
ABOUT = {
    "vi": "Gỡ nội dung trên mạng xã hội và website. Gửi link, nhận báo giá, thanh toán ngay trong bot.",
    "en": "Content removal for social media and websites. Send a link, get a price, pay in the bot.",
}
ABOUT |= {code: words.ABOUT for code, words in MORE.items()}
ABOUT[""] = ABOUT["en"]  # máy dùng ngôn ngữ khác thì đọc tiếng Anh
INTRO = {
    "vi": "MediaRemover nhận gỡ nội dung trên Facebook, TikTok, Instagram, YouTube, Google Maps và nhiều nền tảng khác.\n\n"
    "• Gửi link, nhận báo giá riêng\n• Thanh toán trong bot\n• Theo dõi đơn và nhận tin khi xong\n\nBấm Start để bắt đầu.",
    "en": "MediaRemover handles content removal on Facebook, TikTok, Instagram, YouTube, Google Maps and more.\n\n"
    "• Send a link and get your price\n• Pay in the bot\n• Track your order and get updates\n\nTap Start to begin.",
}
INTRO |= {code: words.INTRO for code, words in MORE.items()}
INTRO[""] = INTRO["en"]  # máy dùng ngôn ngữ khác thì đọc tiếng Anh


def t(lang, key, **values):
    text = MORE[lang].T[key] if lang in MORE else T[key][0 if lang == "vi" else 1]
    return text.format(**values)


def state(lang, key):
    """Khách đọc thì truyền ngôn ngữ; None là chữ cho admin."""
    if lang in MORE:
        return MORE[lang].STATES[key]
    if lang and key == "wait":
        return "Chờ bạn đồng ý giá" if lang == "vi" else "Waiting for your OK"
    lang = lang or "vi"
    return STATES[key][0 if lang == "vi" else 1]


def day(lang, stamp, year=False):
    """Ngày theo giờ Việt Nam, viết theo thói quen của từng thứ tiếng."""
    at = time.gmtime(stamp + 7 * 3600)
    if lang in ("zh", "ja"):
        return (f"{at.tm_year}年" if year else "") + f"{at.tm_mon}月{at.tm_mday}日"
    return time.strftime("%d/%m/%Y" if year else "%d/%m", at)


def eta(lang, text):
    """Thời gian admin gõ bằng tiếng Việt ('2-14 ngày làm việc'), đổi sang ngôn ngữ của khách."""
    if lang in MORE:
        within, *units = MORE[lang].ETA
        short = re.sub(r"^trong (vòng )?", "", text)
        limit = short != text
        for vi, word in zip(("ngày làm việc", "ngày", "giờ", "tuần"), units, strict=True):
            short = re.sub(r"\s*" + vi, ("" if lang in ("zh", "ja") else " ") + word, short)
        return within.format(x=short) if limit else short
    if lang != "vi":
        for vi, en in (
            ("trong vòng ", "within "),
            ("trong ", "within "),
            ("ngày làm việc", "working days"),
            ("ngày", "days"),
            ("giờ", "hours"),
            ("tuần", "weeks"),
        ):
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
    return t(lang, "until", day=day(lang, order.until, year=True))
