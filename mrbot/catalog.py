"""Nền tảng và dạng nội dung. Giá nằm trong cơ sở dữ liệu, admin sửa trong bot."""

import re
import unicodedata
from decimal import ROUND_UP, Decimal

from .lang import MORE

# mã nền tảng: (tên, [(mã dạng, tiếng Việt, tiếng Anh)])
PLATFORMS = {
    "facebook": (
        "Facebook",
        [
            ("me", "Facebook cá nhân", "Personal profile"),
            ("page", "Fanpage", "Page"),
            ("group", "Group", "Group"),
            ("post", "Bài viết", "Post"),
        ],
    ),
    "tiktok": ("TikTok", [("ch", "Kênh", "Account"), ("vid", "Video", "Video"), ("shop", "TikTok Shop", "TikTok Shop")]),
    "instagram": ("Instagram", [("me", "Tài khoản", "Account"), ("media", "Ảnh hoặc video", "Photo or video")]),
    "youtube": ("YouTube", [("ch", "Kênh", "Channel"), ("vid", "Video", "Video"), ("cm", "Bình luận", "Comment")]),
    "threads": ("Threads", [("me", "Tài khoản", "Account"), ("post", "Bài viết", "Post")]),
    "twitter": ("X (Twitter)", [("me", "Tài khoản", "Account"), ("post", "Bài đăng", "Post")]),
    "reddit": ("Reddit", [("me", "Tài khoản", "Account"), ("post", "Bài đăng", "Post"), ("cm", "Bình luận", "Comment")]),
    "blogger": ("Blogger", [("all", "Cả blog", "Whole blog"), ("post", "Bài viết", "Post"), ("cm", "Bình luận", "Comment")]),
    "wordpress": ("WordPress.com", [("all", "Cả blog", "Whole blog"), ("post", "Bài viết", "Post"), ("cm", "Bình luận", "Comment")]),
    "substack": (
        "Substack",
        [("all", "Cả trang", "Whole publication"), ("post", "Bài viết", "Post"), ("cm", "Note hoặc bình luận", "Note or comment")],
    ),
    "discord": ("Discord", [("srv", "Máy chủ", "Server"), ("me", "Tài khoản", "Account"), ("msg", "Tin nhắn", "Message")]),
    "telegram": (
        "Telegram",
        [("ch", "Kênh", "Channel"), ("grp", "Nhóm", "Group"), ("me", "Tài khoản", "Account"), ("post", "Bài đăng", "Post")],
    ),
    "shopee": ("Shopee", [("shop", "Gian hàng", "Shop"), ("item", "Sản phẩm", "Product")]),
    "maps": ("Google Maps", [("place", "Địa điểm", "Place"), ("rev", "Đánh giá", "Review"), ("pic", "Ảnh", "Photo")]),
    "serp": ("Google Search", [("res", "Kết quả tìm kiếm", "Search result")]),
    "website": ("Website khác", [("all", "Cả website", "Whole website"), ("page", "Trang hoặc bài viết", "Page or article")]),
}
ICONS = {
    "facebook": "📘",
    "tiktok": "🎵",
    "instagram": "📸",
    "youtube": "▶️",
    "threads": "🧵",
    "twitter": "✖️",
    "reddit": "👽",
    "blogger": "📝",
    "wordpress": "🖋",
    "substack": "📰",
    "discord": "🎮",
    "telegram": "✈️",
    "shopee": "🛍",
    "maps": "📍",
    "serp": "🔎",
    "website": "🌐",
}
MAX_PRICE = 1_000_000_000


def in_lang(english, lang):
    """Tên dạng nội dung bằng ngôn ngữ của khách, tra theo tên tiếng Anh."""
    return MORE[lang].TYPES[english] if lang in MORE else english


def platform_name(platform, lang="vi"):
    return PLATFORMS[platform][0] if platform != "website" or lang == "vi" else in_lang("Other website", lang)


def platform_label(platform, lang="vi"):
    return f"{ICONS[platform]} {platform_name(platform, lang)}"


def type_name(platform, key, lang="vi"):
    vi, en = next(t[1:] for t in PLATFORMS[platform][1] if t[0] == key)
    return vi if lang == "vi" else in_lang(en, lang)


# Giá đang ghi trên website, chỉ để admin tham khảo: không bao giờ gửi cho khách và không dùng để chốt.
# Đổi giá trên website thì sửa lại ở đây.
WEB_PRICES = {
    ("facebook", "me"): "1.000.000 – 3.000.000đ, 1-72 giờ",
    ("facebook", "page"): "từ 3.000.000đ, 2-14 ngày làm việc",
    ("facebook", "group"): "từ 5.000.000đ, 2-14 ngày làm việc",
    ("facebook", "post"): "500.000 – 2.000.000đ, 1-48 giờ",
    ("tiktok", "ch"): "từ 5.000.000đ, 2-14 ngày làm việc",
    ("tiktok", "vid"): "1.000.000 – 3.000.000đ, 1-7 ngày làm việc",
    ("tiktok", "shop"): "1.000.000 – 3.000.000đ, 1-7 ngày làm việc",
}


def web_prices(platform, may):
    """[(tên dạng, giá trên website)] của các dạng mà link có thể là; dạng website chưa có giá thì bỏ qua."""
    return [(type_name(platform, k), WEB_PRICES[platform, k]) for k in may if (platform, k) in WEB_PRICES]


def type_keys(platform):
    return [t[0] for t in PLATFORMS[platform][1]]


def money(amount):
    return f"{int(amount):,}".replace(",", ".") + "đ"


def dollars(amount, rate):
    """Số đô của một số tiền đồng, làm tròn lên từng cent: đúng cách PayPal và USDT đang tính."""
    return (Decimal(int(amount)) / Decimal(rate)).quantize(Decimal("0.01"), ROUND_UP)


def usd(amount, rate):
    """5200000 -> '$200', 5000000 -> '$192.31'. Chưa đặt tỷ giá thì viết '5,000,000 VND'."""
    if not rate:
        return f"{int(amount):,} VND"
    return f"${dollars(amount, rate):,.2f}".removesuffix(".00")


def plain(text):
    text = unicodedata.normalize("NFD", str(text).lower().replace("đ", "d"))
    return re.sub(r"[^a-z0-9]+", " ", "".join(c for c in text if not unicodedata.combining(c))).strip()


DOLLARS = r"\$\s*\d(?:[\d,]*\d)?(?:\.\d{1,2})?|\d(?:[\d,]*\d)?(?:\.\d{1,2})?\s*(?:\$|usdt|usd)"


def parse_money(text, rate=0):
    """'500k', '1tr5', '1,5 triệu', '1.500.000đ', và '200$', '$1,200' khi có tỷ giá -> số đồng; None nếu không hiểu."""
    if re.fullmatch(DOLLARS, str(text).strip().lower()):
        number = re.sub(r"[^\d.,]", "", str(text))
        if not rate or not re.fullmatch(r"(\d+|\d{1,3}(,\d{3})+)(\.\d{1,2})?", number) or len(number) > 12:
            return None
        value = int(Decimal(number.replace(",", "")) * rate)
        return value if 10_000 <= value <= MAX_PRICE else None
    s = re.sub(r"\s+|(vnd|vnđ|đồng|đ)$", "", str(text).strip().lower())
    s = re.sub(r"(vnd|vnđ|đồng|đ)$", "", s)
    if m := re.fullmatch(r"(\d+)(?:tr|triệu|trieu|m)(\d{1,3})", s):  # 1tr5 = 1.500.000; 1tr250 = 1.250.000
        value = int(m[1]) * 1_000_000 + int(m[2].ljust(3, "0")) * 1000
    elif m := re.fullmatch(r"(\d+)(?:[.,](\d{1,2}))?(?:tr|triệu|trieu|m)", s):
        value = int(m[1]) * 1_000_000 + int((m[2] or "0").ljust(2, "0")) * 10_000
    elif m := re.fullmatch(r"(\d+)(?:k|nghìn|ngàn|nghin|ngan)", s):  # '1.500k' dễ hiểu sai nên không nhận
        value = int(m[1]) * 1000
    elif re.fullmatch(r"\d{1,3}([.,]\d{3})+|\d{4,}", s):
        value = int(re.sub(r"\D", "", s))
    else:
        return None
    return value if 10_000 <= value <= MAX_PRICE else None


OFF_WORDS = {"bo", "tat", "khong", "khong nhan", "khong lam", "off"}


FOREVER = 36500  # số ngày dùng cho bảo hành vĩnh viễn


def parse_warranty(text):
    """'BH 30 ngày' -> 30, 'bảo hành vĩnh viễn' -> FOREVER; None nếu đây không phải phần bảo hành."""
    m = re.fullmatch(r"(?:bh|bao hanh) ?(.*)", plain(text))
    if not m:
        return None
    if m[1] == "vinh vien":
        return FOREVER
    days = re.fullmatch(r"(\d{1,4})(?: ?ngay)?", m[1])
    if not days or not 1 <= int(days[1]) <= 3650:
        raise ValueError(text)
    return int(days[1])


def parse_price(text, rate=0):
    """'5tr, 2-14 ngày, BH 30 ngày' -> (5000000, '2-14 ngày', 30); 'bỏ' -> (None, '', 0); không hiểu -> ValueError."""
    text = str(text).strip()
    if plain(text) in OFF_WORDS:
        return None, "", 0
    # Dấu phẩy có khoảng trắng phía sau mới tách phần; '1,5tr' vẫn là một số.
    first, *rest = re.split(r"\s*[,;|]\s+|\s*[;|]\s*", text)
    amount = parse_money(first, rate)
    if amount is None:
        raise ValueError(text)
    days, words = 0, []
    for part in filter(None, map(str.strip, rest)):
        found = parse_warranty(part)
        if found is None:
            words.append(part)
        else:
            days = found
    return amount, ", ".join(words)[:60], days


_PLATFORM_WORDS = {plain(name): p for p, (name, _) in PLATFORMS.items()} | {
    "x": "twitter",
    "twitter": "twitter",
    "wordpress": "wordpress",
    "website": "website",
    "google map": "maps",
    "google": "serp",
    "serp": "serp",
}
_TYPE_WORDS = {
    ("facebook", "ca nhan"): "me",
    ("facebook", "tai khoan ca nhan"): "me",
    ("facebook", "page"): "page",
    ("facebook", "nhom"): "group",
    ("substack", "binh luan"): "cm",
    ("tiktok", "shop"): "shop",
    ("instagram", "anh"): "media",
    ("instagram", "video"): "media",
}


def parse_table(text, rate=0):
    """Bảng giá dán cả khối (dòng tên nền tảng, rồi '- Dạng: giá'). Trả về (giá đọc được, dòng không hiểu)."""
    found, wrong, platform = {}, [], None
    for raw in str(text).splitlines():
        line = raw.strip().strip("•*").strip()
        if not line:
            continue
        name, colon, value = line.lstrip("-–+ ").partition(":")
        if plain(name) in _PLATFORM_WORDS and not value.strip():
            platform = _PLATFORM_WORDS[plain(name)]
            continue
        if not colon or platform is None:
            wrong.append(line)
            continue
        key = _TYPE_WORDS.get((platform, plain(name))) or next(
            (t[0] for t in PLATFORMS[platform][1] if plain(name) in (plain(t[1]), plain(t[2]))), None
        )
        if not value.strip() and key:
            continue  # dòng để trống: giữ nguyên giá cũ
        try:
            if key is None:
                raise ValueError(line)
            found[platform, key] = parse_price(value, rate)
        except ValueError:
            wrong.append(f"{PLATFORMS[platform][0]}: {line}")
    return found, wrong


def price_note(platform, key, price):
    """Dòng nhật ký khi sửa giá gợi ý, bot và web viết giống nhau."""
    return f"giá gợi ý {platform_name(platform)} · {type_name(platform, key)}: {money(price[0]) if price[0] else 'bỏ'}"
