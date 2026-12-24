"""Nhận dạng link: thuộc nền tảng nào, dạng gì. Không gọi mạng (mở link rút gọn ở opener.py).

Mẫu thử: tests/kieu_link.json. Sửa luật ở đây thì thêm mẫu vào tệp đó.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import parse_qs, unquote, urlsplit

from .catalog import type_keys

ID = re.compile(r"[\w-]{11}", re.A)


@dataclass
class Found:
    link: str
    platform: str | None = None
    may: list = field(default_factory=list)  # các dạng có thể
    sure: bool = False
    note: str = ""  # vì sao chưa chắc, để báo admin
    short: bool = False  # phải mở ra mới biết
    bad: str = ""  # "general": trang chung; "unpriced": loại không có trong danh mục; "other": nền tảng khác
    what: str = ""  # mô tả tiếng Việt cho bad


def yes(*may):
    return {"may": list(may), "sure": len(may) == 1}


def check(note, *may):
    return {"may": list(may), "note": note}


def no(what):
    return {"bad": "unpriced", "what": what}


GENERAL = {"bad": "general"}
SHORT = {"short": True}


def num(x):
    return bool(x) and x.isascii() and x.isdigit()


class Url:
    def __init__(self, raw):
        self.href = raw
        parts = urlsplit(raw)
        self.full_host = (parts.hostname or "").lower().rstrip(".")
        self.path, self.query, self.hash = parts.path or "/", parts.query, "#" + parts.fragment if parts.fragment else ""
        self.q = {k: v[0] for k, v in parse_qs(parts.query, keep_blank_values=True).items()}
        self.s = [x for x in self.path.split("/") if x]


def facebook(h, s, q, u):
    a, b = _low(s, 0), _low(s, 1)

    def post():
        return check("link trỏ tới một bình luận", "post") if "comment_id" in q or "reply_comment_id" in q else yes("post")

    def who():
        return check("địa chỉ không cho biết là trang cá nhân hay Fanpage", "me", "page")

    if h == "fb.watch":
        return yes("post") if s else GENERAL
    if h == "m.me":
        return who() if a else GENERAL
    if h == "fb.me":
        return SHORT if a else GENERAL
    if not a:
        return post() if "story_fbid" in q else GENERAL
    if a == "share":
        if b in ("p", "v", "r") and len(s) > 2:
            return yes("post")
        if b == "g" and len(s) > 2:
            return yes("group")
        return SHORT if b else GENERAL
    if a == "groups":
        if not b or b in ("feed", "discover", "joins", "create"):
            return GENERAL
        t = _low(s, 2)
        if "multi_permalinks" in q or (t in ("posts", "permalink", "videos", "video", "photos", "photo", "reel", "reels") and len(s) > 3):
            return post()
        return check("link thành viên trong group", "me") if t == "user" else yes("group")
    if a == "profile.php":
        return who() if num(q.get("id")) else GENERAL
    if a == "pages":
        return yes("page") if len(s) > 2 else GENERAL
    if a in ("people", "p"):
        return who() if b else GENERAL
    if a in ("permalink.php", "story.php"):
        return post() if "story_fbid" in q else GENERAL
    if a in ("photo.php", "photo"):
        return post() if "fbid" in q or b else GENERAL
    if a in ("watch", "video.php"):
        return post() if "v" in q else GENERAL
    if a in ("reel", "reels", "videos"):
        return post() if b and b != "create" else GENERAL
    if a in ("media", "album.php"):
        return post() if "set" in q or "fbid" in q else GENERAL
    if a == "stories":
        return check("link story, thường tự mất sau 24 giờ", "post") if b else GENERAL
    if a == "events":
        return no("sự kiện Facebook") if num(s[-1]) else GENERAL
    if a in ("marketplace", "commerce"):
        return no("tin bán hàng trên Facebook") if b == "item" or a == "commerce" else GENERAL
    if a == "ads" and b == "library":
        return no("quảng cáo Facebook") if "id" in q else GENERAL
    if a in FACEBOOK_PAGES:
        return GENERAL
    if re.fullmatch(r"\d+_\d+", a) or (b in ("posts", "videos", "photos", "reel", "reels", "photo") and len(s) > 2):
        return post()
    return who() if re.fullmatch(r"[\w.\-%]+", a) else GENERAL


FACEBOOK_PAGES = set(
    "checkpoint login login.php logout.php recover reg r.php two_step_verification settings security help privacy policies terms legal ads "
    "business home.php notifications messages friends bookmarks saved gaming search hashtag dialog sharer sharer.php plugins feeds memories "
    "composer policy.php l.php".split()
)


def tiktok(h, s, q, u):
    a, b = _at(s, 0), _at(s, 1)
    if h in ("vm.tiktok.com", "vt.tiktok.com"):
        return SHORT if a else GENERAL
    if h == "shop.tiktok.com":
        shop = any(re.fullmatch(r"\d{6,}", x) for x in s) or re.search(r"(^|/)(product|pdp|store)(/|$)", "/".join(s))
        return yes("shop") if shop else GENERAL
    if a == "t":
        return SHORT if b else GENERAL
    if a in ("shop", "view"):
        return yes("shop") if b in ("pdp", "store", "product") and len(s) > 2 else GENERAL
    if a.startswith("@") and len(a) > 1:
        if b in ("video", "photo") and len(s) > 2:
            return yes("vid")
        if b == "playlist":
            return no("danh sách phát TikTok")
        return check("link phiên live của kênh", "ch") if b == "live" else yes("ch")
    if (a in ("embed", "player") and num(s[-1])) or (a == "v" and b) or (a == "share" and b == "video" and len(s) > 2):
        return yes("vid")
    return GENERAL


def instagram(h, s, q, u):
    a, b = _low(s, 0), _low(s, 1)
    if h == "ig.me":
        return yes("me") if a == "m" and b else no("nhóm chat Instagram") if a == "j" else GENERAL
    if a in ("p", "reel", "reels", "tv"):
        if not b:
            return GENERAL
        if b == "audio":
            return no("âm thanh Instagram")
        return check("link trỏ tới một bình luận", "media") if _at(s, 2) == "c" else yes("media")
    if a == "stories":
        return check("link story, thường tự mất sau 24 giờ", "media") if len(s) > 2 else yes("me") if b else GENERAL
    if a == "s":
        return check("link tin nổi bật", "media") if b else GENERAL
    if a == "share":
        return yes("media") if b in ("p", "reel") and len(s) > 2 else SHORT if b else GENERAL
    if a in ("_u", "_n"):
        return yes("me") if b else GENERAL
    if a in ("", "explore", "accounts", "direct", "about", "legal", "developer", "web", "challenge", "emails"):
        return GENERAL
    if b in ("p", "reel", "tv") and len(s) > 2:
        return yes("media")
    return yes("me") if re.fullmatch(r"[\w.]{1,30}", a, re.A) else GENERAL


def youtube(h, s, q, u):
    a, b = _low(s, 0), _at(s, 1)

    def video():
        return yes("cm") if "lc" in q else yes("vid")

    playlist = no("danh sách phát YouTube")
    if h == "youtu.be":
        return video() if ID.fullmatch(_at(s, 0)) else GENERAL
    if a == "watch":
        return video() if ID.fullmatch(q.get("v", "")) or ID.fullmatch(b) else playlist if "list" in q else GENERAL
    if a == "playlist" or (a == "embed" and b == "videoseries"):
        return playlist if "list" in q or b else GENERAL
    if a in ("shorts", "live", "embed", "v", "e"):
        return video() if ID.fullmatch(b) else GENERAL
    if a == "clip":
        return check("link đoạn cắt từ một video", "vid") if b else GENERAL
    if a == "post" or (a in ("channel", "c", "user") and _at(s, 2) == "community" and "lb" in q):
        return no("bài cộng đồng YouTube")
    if a in ("channel", "c", "user"):
        return yes("ch") if b else GENERAL
    if a.startswith("@") and len(a) > 1:
        return yes("ch")
    if a in (
        "",
        "feed",
        "results",
        "hashtag",
        "gaming",
        "premium",
        "about",
        "account",
        "t",
        "howyoutubeworks",
        "trending",
        "redirect",
        "signin",
        "login",
        "music",
        "kids",
        "creators",
        "ads",
        "playables",
        "podcasts",
    ):
        return GENERAL
    return check("địa chỉ kênh kiểu cũ", "ch")


def threads(h, s, q, u):
    a, b = _at(s, 0), _at(s, 1)
    if a.startswith("@") and len(a) > 1:
        return yes("post") if b == "post" and len(s) > 2 else yes("me")
    return yes("post") if a in ("t", "share") and b else GENERAL


def twitter(h, s, q, u):
    a, b = _low(s, 0), _low(s, 1)
    if h in ("pic.x.com", "pic.twitter.com"):
        return yes("post") if a else GENERAL
    if a == "i":
        if (b == "web" and _at(s, 2) == "status" and num(_at(s, 3))) or (b in ("status", "article") and num(_at(s, 2))):
            return yes("post")
        if b == "user" and num(_at(s, 2)):
            return yes("me")
        what = {
            "lists": "danh sách trên X",
            "communities": "cộng đồng trên X",
            "spaces": "buổi trực tiếp trên X",
            "broadcasts": "buổi trực tiếp trên X",
        }.get(b)
        return no(what) if what else GENERAL
    if a == "intent":
        return yes("me") if b in ("user", "follow") and ("screen_name" in q or "user_id" in q) else GENERAL
    if a in (
        "",
        "home",
        "search",
        "explore",
        "messages",
        "settings",
        "notifications",
        "compose",
        "share",
        "login",
        "signup",
        "logout",
        "hashtag",
        "tos",
        "privacy",
        "jobs",
        "about",
        "status",
        "statuses",
        "download",
    ):
        return GENERAL
    if b in ("status", "statuses", "article") and num(_at(s, 2)):
        return yes("post")
    if b == "lists" and len(s) > 2:
        return no("danh sách trên X")
    return yes("me") if re.fullmatch(r"@?\w{1,15}", a, re.A) else GENERAL


def reddit(h, s, q, u):
    if h in ("i.redd.it", "v.redd.it", "preview.redd.it"):
        return check("link tệp ảnh hoặc video, chưa rõ bài nào", "post") if s else GENERAL
    if h == "redd.it":
        return yes("post") if s else GENERAL
    a, b = _low(s, 0), _at(s, 1)
    sub = a in ("r", "u", "user")
    t = s[2:] if sub else s
    if sub and not b:
        return GENERAL
    if _at(t, 0) == "comments" and len(t) > 1:
        return yes("cm") if len(t) > 3 else yes("post")
    if a in ("gallery", "video", "poll") and b:
        return yes("post")
    if sub and _at(t, 0) == "s" and len(t) > 1:
        return SHORT
    if a in ("u", "user"):
        return no("bộ sưu tập cộng đồng Reddit") if _at(t, 0) == "m" else yes("me")
    if a == "r":
        return GENERAL if b.lower() in ("all", "popular", "mod") else no("cộng đồng Reddit (cả subreddit)")
    return GENERAL


_MONTHS = re.compile(r"/\d{4}(/\d{2}){0,2}/?")


def blogger(h, s, q, u):
    if h == "blogger.com" or h.endswith(".blogger.com"):
        a = _at(s, 0)
        if a == "comment.g" or (a.startswith("comment") and "postID" in q):
            return yes("cm")
        return no("hồ sơ người viết Blogger") if a == "profile" and len(s) > 1 else GENERAL
    if h.startswith("blogspot."):
        return GENERAL
    if re.search(r"(^|\.)bp\.blogspot\.com$", h):
        return check("link tệp ảnh, chưa rõ bài nào", "post")
    if re.match(r"#c\d+", u.hash) or "showComment" in q:
        return yes("cm")
    if re.fullmatch(r"/(\d{4}/\d{2}/[^/]+\.html|p/[^/]+\.html)", u.path):
        return yes("post")
    if not s or s[0] in ("search", "feeds", "index.html") or _MONTHS.fullmatch(u.path):
        return yes("all")
    return check("đường dẫn lạ trên Blogger", "all", "post")


def wordpress(h, s, q, u):
    if h == "wp.me":
        return SHORT if s else GENERAL
    if h == "wordpress.com" or re.fullmatch(r"(public-api|developer|learn|support|[a-z]{2}|[a-z]{2}-[a-z]{2})\.wordpress\.com", h):
        return GENERAL
    if h.endswith(".files.wordpress.com"):
        return check("link tệp ảnh, chưa rõ bài nào", "post")
    if re.match(r"#comment-\d+", u.hash):
        return yes("cm")
    if any(num(q.get(k)) for k in ("p", "page_id", "attachment_id")):
        return yes("post")
    return yes("all") if not s or s[0] in ("category", "tag", "author", "page", "feed") or _MONTHS.fullmatch(u.path) else yes("post")


def substack(h, s, q, u):
    t, a = s, _at(s, 0)
    if any(re.fullmatch(r"c-\d+", x) for x in s):
        return yes("cm")
    if h == "open.substack.com":
        if a != "pub" or len(s) < 2:
            return GENERAL
        t = s[2:]
    elif h == "substack.com":
        if any(re.fullmatch(r"p-\d+", x) for x in s) or (a == "inbox" and _at(s, 1) == "post" and len(s) > 2):
            return yes("post")
        if a == "chat":
            return no("khung chat Substack")
        return yes("all") if (a.startswith("@") and len(a) > 1) or (a == "profile" and len(s) > 1) else GENERAL
    elif h in ("support.substack.com", "cdn.substack.com"):
        return GENERAL
    if _at(t, 0) == "p" and len(t) > 1:
        return yes("cm") if _at(t, 2) == "comment" and len(t) > 3 else yes("post")
    if _at(t, 0) in ("i", "cp") and len(t) > 1:
        return yes("post")
    return no("khung chat Substack") if _at(t, 0) == "chat" else yes("all")


def discord(h, s, q, u):
    a, b = _low(s, 0), _at(s, 1)
    if h == "discord.gg":
        return yes("srv") if a else GENERAL
    if h in ("cdn.discordapp.com", "media.discordapp.net"):
        return check("link tệp đính kèm, chưa rõ tin nhắn nào", "msg") if a == "attachments" else GENERAL
    if a in ("invite", "servers"):
        return yes("srv") if b else GENERAL
    if a == "users":
        return yes("me") if num(b) else GENERAL
    if a == "channels":
        if num(_at(s, 3)):
            return yes("msg")
        if b == "@me":
            return check("link cuộc trò chuyện riêng", "msg", "me") if num(_at(s, 2)) else GENERAL
        return yes("srv") if num(b) else GENERAL
    if a == "events" and num(b):
        return no("sự kiện Discord")
    if a in ("application-directory", "oauth2", "discovery") and len(s) > 1:
        return no("ứng dụng Discord")
    return GENERAL


_TG_NAME = re.compile(r"[a-z]\w{3,31}", re.I | re.A)


def telegram(h, s, q, u):
    def name(x):
        return bool(_TG_NAME.fullmatch(x or ""))

    def who():
        return yes("me") if "start" in q or "startapp" in q else check("chưa rõ là kênh, nhóm hay tài khoản", "ch", "grp", "me")

    if h == "web.telegram.org":
        x = re.sub(r"^#/?(im\?p=)?", "", u.hash)
        if x.startswith("@") and name(x[1:]):
            return who()
        return check("link mở trên Telegram Web", "ch", "grp") if re.match(r"-\d+", x) else yes("me") if re.match(r"\d+", x) else GENERAL
    if sub := re.fullmatch(r"([a-z]\w{3,31})\.t\.me", h, re.I | re.A):
        s = [sub[1], *s]
    a, b = _at(s, 0), _at(s, 1)
    low = a.lower()
    if low == "s":
        return (yes("post") if num(_at(s, 2)) else yes("ch")) if name(b) else GENERAL
    if low == "c":
        if not num(b):
            return GENERAL
        return yes("post") if num(_at(s, 2)) else check("nhóm hoặc kênh riêng tư", "ch", "grp")
    if re.fullmatch(r"(\+|%2B)\d{6,15}", a, re.I):
        return yes("me")
    if re.match(r"(\+|%2B).", a, re.I) or (low == "joinchat" and b):
        return check("link mời riêng, chưa rõ kênh hay nhóm", "ch", "grp")
    if low in ("contact", "m"):
        return yes("me") if b else GENERAL
    if low == "boost":
        return check("link tăng cấp, chưa rõ kênh hay nhóm", "ch", "grp") if name(b) else GENERAL
    if low in ("addstickers", "addemoji"):
        return no("bộ nhãn dán Telegram")
    if low == "addlist":
        return no("thư mục chat Telegram")
    if not name(a) or low in (
        "share",
        "proxy",
        "socks",
        "login",
        "setlanguage",
        "addtheme",
        "addstyle",
        "confirmphone",
        "invoice",
        "giftcode",
        "newbot",
        "call",
        "oauth",
        "faq",
        "apps",
        "blog",
    ):
        return GENERAL
    if num(b):
        return yes("post")
    if b == "s" and len(s) > 2:
        return check("link story Telegram", "post")
    return check("link ứng dụng trong bot", "me") if b and b != "a" else who()


def shopee(h, s, q, u):
    if re.search(r"(^|\.)(shp\.ee|shope\.ee)$", h) or h.startswith("s.shopee."):
        return SHORT if s else GENERAL
    if re.match(r"(live|sv)\.shopee\.", h):
        return no("video hoặc phiên live Shopee") if s else GENERAL
    if not h.startswith("shopee."):
        return GENERAL
    t = s[1:] if _at(s, 0) == "universal-link" else s
    a = _low(t, 0)
    if (
        (t and re.search(r"-i\.\d+\.\d+$", t[-1]))
        or (a == "product" and num(_at(t, 1)) and num(_at(t, 2)))
        or (a == "opaanlp" and num(_at(t, 2)))
    ):
        return yes("item")
    if a == "shop":
        return yes("shop") if num(_at(t, 1)) else GENERAL
    if not a or len(t) > 1 or "-cat." in a or a in SHOPEE_PAGES:
        return GENERAL
    return yes("shop") if re.fullmatch(r"[\w.\-]+", a, re.A) else GENERAL


SHOPEE_PAGES = set(
    "search mall cart buyer user daily_discover flash_sale m blog events verify affiliate find_similar_products shop-collection "
    "docs legaldoc web product categories checkout error_page".split()
)


def maps(h, s, q, u):
    def place(note):
        return check(note, "place", "rev", "pic")

    if h in ("maps.app.goo.gl", "goo.gl"):
        return SHORT if s else GENERAL
    if h == "g.page":
        return place("link hồ sơ doanh nghiệp, chưa rõ gỡ địa điểm hay đánh giá") if s else GENERAL
    if h == "search.google.com":
        return place("link trang đánh giá của địa điểm") if "placeid" in q else GENERAL
    t = s[1:] if _at(s, 0) == "maps" else s
    a = _at(t, 0)
    if a == "contrib":
        if len(t) < 2:
            return GENERAL
        return check("link trang người đóng góp", "pic" if _at(t, 2) == "photos" else "rev")
    if a == "reviews":
        return yes("rev")
    if a == "d":
        return no("bản đồ tự tạo trên Google")
    if a == "dir":
        return GENERAL
    if q.get("map_action") == "pano" or re.search(r",3a,|!1e2!3m\d+!1s", unquote(u.path + "?" + u.query)):
        return check("link đang mở một ảnh", "pic", "place")
    if a == "place" or (a == "search" and (len(t) > 1 or "query" in q)) or any(k in q for k in ("cid", "q", "query_place_id", "ftid")):
        return place("link địa điểm, chưa rõ gỡ địa điểm, đánh giá hay ảnh")
    return GENERAL


def serp(h, s, q, u):
    if h in ("share.google", "g.co"):
        return SHORT if s else GENERAL
    if any(k in q for k in ("q", "imgurl", "kgmid", "tbs")) or ("p" in q and "yahoo" in h):
        return yes("res") if "google" in h else check("kết quả trên công cụ tìm kiếm khác Google", "res")
    return GENERAL


def website(h, s, q, u):
    home = (not s and not u.query) or (len(s) == 1 and re.fullmatch(r"(index|home|default)(\.\w+)?", s[0], re.I))
    return yes("all") if home else yes("page")


RULES = {
    f.__name__: f
    for f in (
        facebook,
        tiktok,
        instagram,
        youtube,
        threads,
        twitter,
        reddit,
        blogger,
        wordpress,
        substack,
        discord,
        telegram,
        shopee,
        maps,
        serp,
        website,
    )
}
HOSTS = [
    (p, re.compile(rx))
    for p, rx in (
        ("facebook", r"(^|\.)(facebook\.com|fb\.com)$|^(fb\.watch|fb\.me|m\.me)$"),
        ("tiktok", r"(^|\.)tiktok\.com$"),
        ("instagram", r"(^|\.)(instagram\.com|instagr\.am)$|^ig\.me$"),
        ("youtube", r"(^|\.)(youtube\.com|youtube-nocookie\.com)$|^youtu\.be$"),
        ("threads", r"(^|\.)threads\.(net|com)$"),
        ("twitter", r"(^|\.)(x|twitter|vxtwitter|fxtwitter|fixupx|fixvx)\.com$"),
        ("reddit", r"(^|\.)(reddit\.com|redd\.it)$"),
        ("blogger", r"(^|\.)(blogspot\.(com?\.)?[a-z]{2,3}|blogger\.com)$"),
        ("wordpress", r"(^|\.)wordpress\.com$|^wp\.me$"),
        ("substack", r"(^|\.)substack\.com$"),
        ("discord", r"(^|\.)(discord\.com|discordapp\.com|discordapp\.net)$|^discord\.gg$"),
        ("telegram", r"(^|\.)t\.me$|^(telegram\.(me|dog)|web\.telegram\.org)$"),
        ("shopee", r"(^|\.)shopee\.(vn|sg|ph|tw|pl|cl|co\.id|co\.th|com\.(my|br|mx|co|ar))$|(^|\.)(shp|shope)\.ee$"),
    )
]
GOOGLE = re.compile(r"(?:(maps|images|search)\.)?google\.(?:com?\.)?[a-z]{2,3}")
OTHER = re.compile(
    r"(^|\.)(linkedin\.com|lnkd\.in|pinterest\.[a-z.]+|pin\.it|zalo\.me|lazada\.[a-z.]+|tiki\.vn|sendo\.vn|vk\.com|"
    r"bilibili\.(com|tv)|snapchat\.com|quora\.com|twitch\.tv|bsky\.app|whatsapp\.com|wa\.me|tumblr\.com|medium\.com|"
    r"amazon\.[a-z.]+|temu\.com|weibo\.com|douyin\.com)$"
)
SHORTENERS = {
    "bit.ly",
    "tinyurl.com",
    "t.co",
    "is.gd",
    "cutt.ly",
    "rebrand.ly",
    "shorturl.at",
    "ow.ly",
    "s.id",
    "buff.ly",
    "rb.gy",
    "t.ly",
    "v.gd",
    "goo.gl",
}
SEARCH = re.compile(r"((\w+\.)?bing\.com|duckduckgo\.com|(\w+\.)?search\.yahoo\.com|coccoc\.com|yandex\.(com|ru))")
SUBS = re.compile(r"^(www|m|mobile|web|mbasic|touch|free|old|new|np|amp|ptb|canary|music|vi-vn|en-gb)\.(?=[^.]+\.[^.]+)")


def _at(s, i):
    return s[i] if len(s) > i else ""


def _low(s, i):
    return _at(s, i).lower()


def platform_of(h, u):
    for p, rx in HOSTS:
        if rx.search(h):
            return p
    if h in ("maps.app.goo.gl", "g.page") or (h == "goo.gl" and u.path.startswith("/maps/")):
        return "maps"
    if h == "share.google" or (h == "g.co" and u.path.startswith("/kgs/")):
        return "serp"
    if GOOGLE.fullmatch(h):
        on_maps = h.startswith("maps.") or re.match(r"/maps(/|$)", u.path) or (h.startswith("search.") and u.path.startswith("/local/"))
        return "maps" if on_maps else "serp"
    return "serp" if SEARCH.fullmatch(h) else "website"


def unwrap(u):
    """Link chuyển tiếp (l.facebook.com, google.com/url…): lấy link thật nằm bên trong."""
    for _ in range(3):
        h, to = re.sub(r"^www\.", "", u.full_host), None
        if re.fullmatch(r"lm?\.(facebook|instagram|threads)\.(com|net)", h) or (
            h == "facebook.com" and re.fullmatch(r"/(l|flx/warn|sharer/sharer|sharer)(\.php)?/?", u.path)
        ):
            to = u.q.get("u")
        elif re.search(r"(^|\.)facebook\.com$", h) and re.match(r"/login(\.php)?/?$", u.path):
            to = u.q.get("next")
        elif GOOGLE.fullmatch(h) and u.path == "/url":
            to = u.q.get("q") or u.q.get("url")
        elif GOOGLE.fullmatch(h) and u.path.startswith("/amp/s/"):
            to = "https://" + u.path[7:] + ("?" + u.query if u.query else "")
        elif h == "youtube.com" and u.path == "/redirect":
            to = u.q.get("q")
        elif h == "youtube.com" and u.path == "/attribution_link" and "u" in u.q:
            to = "https://www.youtube.com" + u.q["u"]
        elif h == "t.me" and re.fullmatch(r"/(share|msg)(/url)?/?", u.path):
            to = u.q.get("url")
        if not to or not re.match(r"https?://", to, re.I):
            return u
        u = Url(to)
    return u


def find_links(text):
    """Mọi link trong tin nhắn, bỏ dấu câu dính ở cuối."""
    text = str(text).replace("\\", "/")
    found = re.findall(r"https?://[^\s<>\"]+", text, re.I) or [
        m[0] for m in re.finditer(r"(?<![\w@.])(?:[a-z0-9-]+\.)+[a-z]{2,}(?::\d+)?(?:[/?#][^\s<>\"]*)?", text, re.I | re.A)
    ]
    out = []
    for x in found:
        x = re.sub(r"[.,;:!?'”’»\]]+$", "", x)
        if x.endswith(")") and "(" not in x:
            x = re.sub(r"[).,;:!?]+$", "", x)
        if x not in out:
            out.append(x)
    return out


def recognise(text) -> Found | None:
    raw = next(iter(find_links(text)), None)
    if not raw or len(raw) > 2000:
        return None
    try:
        u = unwrap(Url(raw if re.match(r"https?:", raw, re.I) else "https://" + raw))
    except ValueError:
        return None
    h = u.full_host if u.full_host == "web.telegram.org" else SUBS.sub("", u.full_host)
    if not re.search(r"\.[a-z][a-z0-9-]+$", h) or re.search(r"\.(local|localhost|internal|test)$", h):
        return None
    if h in SHORTENERS and not (h == "goo.gl" and u.path.startswith("/maps/")):
        return Found(u.href, short=True)
    if OTHER.search(h):
        return Found(u.href, bad="other", what=".".join(h.split(".")[-2:]))
    p = platform_of(h, u)
    result = RULES[p](h, u.s, u.q, u)
    if result.get("short"):
        result = {"short": True, "may": type_keys(p), "note": "link rút gọn, bot không mở được"}
    return Found(u.href, p, **result)
