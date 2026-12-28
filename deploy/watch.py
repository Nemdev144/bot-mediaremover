"""Canh chừng bot: một chương trình riêng chạy mỗi phút, nhắn cho admin khi bot ngừng, chạy lại hoặc gặp lỗi.

Nhắn bằng chính token của bot, nên bot đã tắt thì tin vẫn gửi được. Dùng BOT_TOKEN, ADMIN_IDS và HTTP_PORT của bot.
Tham số: nơi ghi trạng thái.
"""

import json
import os
import sys
import time
import urllib.error
import urllib.request
from html import escape
from pathlib import Path

NAME = "Bot MediaRemover"
FAILS = 3  # mấy lần hỏng liên tiếp mới báo, để lúc cập nhật bot không báo nhầm
REMIND = 3 * 3600
ERROR_GAP = 3600
WHY = {
    "telegram": "Bot còn chạy nhưng không liên lạc được với Telegram. Kiểm tra mạng, hoặc token vừa bị đổi.",
    "conflict": "Cùng một token đang chạy ở hai nơi. Tắt bot đang chạy ở nơi khác.",
    "polling": "Bot còn chạy nhưng đã ngừng nhận tin nhắn.",
    "off": "Bot đã tắt hoặc không trả lời.",
}


def look(url):
    """(ổn?, thông tin)"""
    try:
        with urllib.request.urlopen(url, timeout=10) as r:
            return True, json.load(r)
    except urllib.error.HTTPError as exc:
        try:
            return False, json.load(exc)
        except ValueError:
            return False, {"result": "off"}
    except Exception:  # không nối được, hoặc bot tắt giữa chừng
        return False, {"result": "off"}


def clock(at):
    return time.strftime("%H:%M %d/%m", time.gmtime(at + 7 * 3600))


def span(seconds):
    minutes = max(1, round(seconds / 60))
    return f"{minutes} phút" if minutes < 120 else f"{minutes // 60} giờ {minutes % 60} phút"


def judge(old, ok, info, now):
    """(trạng thái mới, tin cần gửi hoặc '')."""
    new = dict(old)
    if not ok:
        new["since"] = old.get("since") or now
        new["fails"] = old.get("fails", 0) + 1
        if new["fails"] < FAILS or now - old.get("told", 0) < REMIND:
            return new, ""
        again = "vẫn chưa chạy lại" if old.get("told") else "ngừng hoạt động"
        new["told"] = now
        why = WHY.get(info.get("result"), WHY["off"])
        return new, f"🔴 <b>{NAME} {again}</b>\nTừ {clock(new['since'])}.\n{escape(why)}"
    text = f"🟢 <b>{NAME} đã chạy lại</b>\nGián đoạn khoảng {span(now - old['since'])}." if old.get("told") else ""
    new.update(since=0, fails=0, told=0)
    started, errors = info.get("started", 0), info.get("errors", 0)
    if old.get("started") and started != old["started"]:
        new["restarts"] = [at for at in old.get("restarts", []) if now - at < 1800] + [now]
        new["errors"] = 0
        if len(new["restarts"]) >= 3 and not text:
            text = f"🟠 <b>{NAME} khởi động lại {len(new['restarts'])} lần trong 30 phút</b>\nCó thể bot đang gặp lỗi lặp lại."
            new["restarts"] = []
    new["started"] = started
    if errors > new.get("errors", 0) and not text and now - old.get("error_told", 0) >= ERROR_GAP:
        text = f"🟠 <b>{NAME} vừa gặp {errors - new.get('errors', 0)} lỗi</b>\nBot vẫn đang chạy. Chi tiết nằm trong nhật ký của bot."
        new.update(errors=errors, error_told=now)
    if info.get("backup", 0) > 26 and not text and now - old.get("backup_told", 0) >= 86400:
        text = f"🟠 <b>{NAME}: chưa sao lưu dữ liệu {info['backup']} giờ rồi</b>\nBot vẫn đang chạy. Kiểm tra ổ đĩa và mrbot-backup trên máy chủ."
        new["backup_told"] = now
    return new, text


def send(text):
    """True nếu ít nhất một admin nhận được."""
    reached = False
    for chat in filter(None, os.environ["ADMIN_IDS"].replace(",", " ").split()):
        body = json.dumps({"chat_id": int(chat), "text": text, "parse_mode": "HTML"}).encode()
        url = f"https://api.telegram.org/bot{os.environ['BOT_TOKEN']}/sendMessage"
        try:
            urllib.request.urlopen(urllib.request.Request(url, body, {"Content-Type": "application/json"}), timeout=15).close()
            reached = True
        except OSError as exc:  # không in địa chỉ vì có chứa token
            print("chưa gửi được cảnh báo:", type(exc).__name__, getattr(exc, "code", ""))
    return reached


def main():
    path = Path(sys.argv[1])
    try:
        old = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        old = {}
    ok, info = look(f"http://127.0.0.1:{os.environ.get('HTTP_PORT') or 8120}/health")
    new, text = judge(old, ok, info, time.time())
    if text:
        print(text.replace("\n", " | "))
        if not send(text):  # chưa ai biết thì phút sau thử lại
            keep = ("told", "error_told", "errors", "restarts", "since", "backup_told")
            new = {**new, **{k: old.get(k, [] if k == "restarts" else 0) for k in keep if ok or k != "since"}}
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(new), "utf-8")
    temp.replace(path)


if __name__ == "__main__":
    main()
