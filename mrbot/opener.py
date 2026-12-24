"""Mở link rút gọn để biết link gốc, và xem trang t.me để biết kênh hay nhóm.

Chỉ gửi yêu cầu tới các tên miền trong CAN_OPEN, nên khách không thể dùng bot để truy cập máy chủ nội bộ:
link đích chỉ được đọc địa chỉ, không bao giờ được tải.
"""

from __future__ import annotations

import logging
import re
from dataclasses import replace
from urllib.parse import urljoin, urlsplit

import httpx

from .links import SHORTENERS, Found, recognise

log = logging.getLogger(__name__)
HEADERS = {"User-Agent": "MediaRemoverBot/1.0", "Accept-Language": "en-US,en;q=0.9"}
CAN_OPEN = SHORTENERS | {
    "vt.tiktok.com",
    "vm.tiktok.com",
    "maps.app.goo.gl",
    "fb.me",
    "wp.me",
    "share.google",
    "g.co",
    "shp.ee",
    "shope.ee",
}
MAX_HOPS = 5
MAX_PAGE = 200_000


def can_open(url):
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if parts.scheme not in ("http", "https") or parts.port not in (None, 80, 443):
        return False
    bare = re.sub(r"^www\.", "", host)
    return (
        bare in CAN_OPEN
        or bool(re.fullmatch(r"[a-z]{2}\.shp\.ee|s\.shopee\.[a-z.]{2,6}", bare))
        or (bare in ("facebook.com", "m.facebook.com", "instagram.com") and parts.path.startswith("/share/"))
        or (bare == "tiktok.com" and parts.path.startswith("/t/"))
        or (bare in ("reddit.com", "old.reddit.com") and bool(re.match(r"/(r|u|user)/[^/]+/s/", parts.path)))
    )


async def open_short(found: Found, client: httpx.AsyncClient) -> Found:
    """Link gốc đã nhận dạng; mở không được thì trả lại link cũ (vẫn short=True)."""
    url = found.link
    try:
        for _ in range(MAX_HOPS):
            if not can_open(url):
                return found
            async with client.stream("GET", url, headers=HEADERS, follow_redirects=False) as response:
                target = response.headers.get("location")
                if not response.is_redirect or not target:
                    return found
            url = urljoin(url, target)
            result = recognise(url)
            if result is None:
                return found
            if not result.short:
                return result
            url = result.link
    except (httpx.HTTPError, httpx.InvalidURL, ValueError) as exc:
        log.info("không mở được link rút gọn: %s", type(exc).__name__)
    return found


def telegram_kind(page):
    """Dạng của một tên t.me theo trang giới thiệu công khai: (mã, chắc chắn?)."""
    extra = " ".join(re.findall(r'tgme_page_extra">([^<]*)', page)).lower()
    if re.search(r"\d\s*subscribers?\b", extra):
        return "ch", True
    if re.search(r"\d\s*members?\b", extra):
        return "grp", True
    if "monthly users" in extra or "Start Bot" in page:
        return "me", True
    return None, False


async def look_at_telegram(found: Found, client: httpx.AsyncClient) -> Found:
    match = re.match(r"https?://(?:www\.)?(?:t\.me|telegram\.me|telegram\.dog)/([a-z]\w{3,31})/?(?:[?#]|$)", found.link, re.I | re.A)
    if found.platform != "telegram" or len(found.may) < 3 or not match:
        return found
    try:
        async with client.stream("GET", f"https://t.me/{match[1]}", headers=HEADERS, follow_redirects=False) as response:
            if response.status_code != 200:
                return found
            page = b""
            async for chunk in response.aiter_bytes():
                page += chunk
                if len(page) > MAX_PAGE:
                    break
    except httpx.HTTPError:
        return found
    key, sure = telegram_kind(page.decode("utf-8", "replace"))
    return replace(found, may=[key], sure=sure, note="") if key else found


async def identify(text, client) -> Found | None:
    found = recognise(text)
    if found and found.short:
        found = await open_short(found, client)
    if found and not found.short and not found.bad:
        found = await look_at_telegram(found, client)
    return found
