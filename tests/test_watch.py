"""Cảnh báo khi bot ngừng: bot tự biết mình có ổn không, và nơi canh chừng nhắn đúng lúc, không nhắn dồn."""

import importlib.util
import json
import time
from pathlib import Path
from types import SimpleNamespace as N

import pytest
from telegram.error import Conflict, NetworkError, TimedOut

from mrbot.payments import Receiver
from tests.test_flow import SECRET, run

spec = importlib.util.spec_from_file_location("watch", Path(__file__).parents[1] / "deploy" / "watch.py")
watch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(watch)
UP = {"result": "up", "started": 5, "errors": 0}


def play(steps, old=None):
    """Mỗi bước là một phút; trả về các tin đã gửi."""
    state, sent = old or {}, []
    for i, (ok, info) in enumerate(steps):
        state, text = watch.judge(state, ok, info, 1_000_000 + i * 60)
        sent += [(i, text)] if text else []
    return sent


def test_short_break_is_silent():
    assert play([(True, UP), (False, {}), (False, {}), (True, UP | {"started": 9})]) == []


def test_down_then_up():
    sent = play([(True, UP)] + [(False, {"result": "off"})] * 10 + [(True, UP)] * 3)
    assert [i for i, _ in sent] == [3, 11]
    assert "ngừng hoạt động" in sent[0][1] and "đã chạy lại" in sent[1][1] and "10 phút" in sent[1][1]


def test_long_break_is_repeated_every_three_hours():
    sent = play([(False, {"result": "off"})] * 400)
    assert [i for i, _ in sent] == [2, 182, 362] and "vẫn chưa chạy lại" in sent[1][1]


@pytest.mark.parametrize("why", ["telegram", "conflict", "polling", "off"])
def test_reason(why):
    assert watch.escape(watch.WHY[why]) in play([(False, {"result": why})] * 3)[0][1]


def test_restart_loop():
    sent = play([(True, UP | {"started": i}) for i in range(1, 6)])
    assert len(sent) == 1 and "khởi động lại 3 lần" in sent[0][1]


def test_errors_once_an_hour():
    sent = play([(True, UP | {"errors": i}) for i in range(100)])
    assert [i for i, _ in sent] == [1, 61] and "vừa gặp 60 lỗi" in sent[1][1]
    assert play([(True, UP | {"errors": 4}), (True, UP | {"errors": 4})])[1:] == []


@pytest.mark.parametrize("first", ["down", "up", "error"])
def test_unsent_alert_is_tried_again(tmp_path, monkeypatch, first):
    path, tries = tmp_path / "s.json", []
    old = {
        "down": {"fails": 2, "since": time.time() - 120, "started": 5},
        "up": {"fails": 9, "since": time.time() - 600, "told": time.time() - 400, "started": 5},
        "error": {"started": 5, "errors": 0},
    }[first]
    path.write_text(json.dumps(old))
    monkeypatch.setattr(watch.sys, "argv", ["watch", str(path)])
    answer = {"down": (False, {"result": "off"}), "up": (True, UP), "error": (True, UP | {"errors": 2})}[first]
    monkeypatch.setattr(watch, "look", lambda url: answer)
    monkeypatch.setattr(watch, "send", lambda text: tries.append(text) or len(tries) > 1)
    for _ in range(4):
        watch.main()
    assert len(tries) == 2 and tries[0].split("\n")[0] == tries[1].split("\n")[0]


def test_look_at_a_real_port(tmp_path):
    state = {"ok": True}
    r = Receiver(
        N(http_port=0, hub_secret=SECRET), None, None, lambda: (state["ok"], {"result": "up" if state["ok"] else "conflict", "errors": 3})
    )
    url = f"http://127.0.0.1:{r.port}/health"
    assert watch.look(url) == (True, {"ok": True, "result": "up", "errors": 3})
    state["ok"] = False
    assert watch.look(url)[0] is False and watch.look(url)[1]["result"] == "conflict"
    r.stop()
    assert watch.look(url) == (False, {"result": "off"})


def test_bot_knows_its_own_health(tmp_path):
    async def story(w):
        bot, app = w.bot, w.bot.app
        assert bot.health() == (True, {"result": "up", "started": int(bot.started), "errors": 0})
        app.updater._running = False
        bot.started -= 100
        assert bot.health()[1]["result"] == "polling"  # chưa chạy vòng nhận tin
        app.updater._running = True
        assert bot.health()[0]
        await bot.on_error(None, N(error=NetworkError("x")))
        await bot.on_error(None, N(error=TimedOut()))
        assert bot.errors == 0
        await bot.on_error(None, N(error=KeyError("x")))
        assert bot.errors == 1 and bot.health()[0]
        await bot.on_error(None, N(error=Conflict("x")))
        assert bot.health()[1]["result"] == "conflict" and bot.errors == 1
        bot.conflict = 0
        bot.alive -= 300
        assert bot.health()[1]["result"] == "telegram"
        await bot.pulse()
        assert bot.health()[0]
        w.tg.waiting = 3  # Telegram giữ tin mà bot không lấy
        bot.alive -= 70
        await bot.pulse()
        assert bot.health()[0]
        bot.deaf -= 300
        assert bot.health()[1]["result"] == "polling"
        w.tg.waiting = 0
        bot.alive -= 70
        await bot.pulse()
        assert bot.health()[0]
        app.updater._running = False

    run(tmp_path, story)


def test_health_answer_has_no_secrets(tmp_path):
    async def story(w):
        text = json.dumps(w.bot.health())
        assert "1:x" not in text and set(w.bot.health()[1]) == {"result", "started", "errors"}

    run(tmp_path, story)


@pytest.mark.parametrize("ids", ["900, 901", "900 901", "900,901"])
def test_alert_goes_to_every_admin_and_never_prints_the_token(monkeypatch, capsys, ids):
    calls = []

    def call(request, timeout):
        calls.append((request.full_url, json.loads(request.data)))
        if len(calls) == 1:
            raise OSError("https://api.telegram.org/bot7:SECRET")
        return N(close=lambda: None)

    monkeypatch.setenv("BOT_TOKEN", "7:SECRET")
    monkeypatch.setenv("ADMIN_IDS", ids)
    monkeypatch.setattr(watch.urllib.request, "urlopen", call)
    assert watch.send("x") is True
    assert [body["chat_id"] for _, body in calls] == [900, 901] and calls[0][0] == "https://api.telegram.org/bot7:SECRET/sendMessage"
    assert "SECRET" not in capsys.readouterr().out


def test_missing_backup_once_a_day():
    sent = play([(True, UP | {"backup": 30})] * 1500)
    assert [i for i, _ in sent] == [0, 1440] and "chưa sao lưu" in sent[0][1]
    assert play([(True, UP | {"backup": 25})] * 5) == []


def test_one_short_conflict_is_not_an_alert():
    """Bot báo trùng nơi chạy trong 110 giây, tức nhiều nhất hai lần hỏi: chưa đủ ba lần để báo."""
    assert play([(True, UP)] + [(False, {"result": "conflict"})] * 2 + [(True, UP)]) == []
