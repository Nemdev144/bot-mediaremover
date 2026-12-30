"""Bảy ngôn ngữ như website: đủ câu, đúng chỗ trống, và khách đi hết một đơn chỉ thấy tiếng của mình."""

import re

import pytest
from telegram.error import NetworkError
from test_flow import ADMIN, GROUP, KH, buttons_in, run

from mrbot.catalog import PLATFORMS
from mrbot.commands import MENUS
from mrbot.lang import MORE
from mrbot.texts import ABOUT, FLAGS, IN_VIETNAMESE, INTRO, LANGS, STATES, T, day, eta

PAY = {"usdt_address": "Txyz", "usdt_rate": 26000, "stars_rate": 338, "support": "@hotro"}
VIETNAMESE = re.compile(r"[ăđơưạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỵỷỹĂĐƠƯ]")
ALLOWED = ("Tiếng Việt", "Chọn ngôn ngữ")


def shape(text):
    """Những gì mọi bản dịch phải giống nhau: chỗ trống, thẻ, lệnh, và khoảng trắng ở đầu câu."""
    commands = re.findall(r"^/\w+", text, re.M) + re.findall(r"<code>(/\w+)", text)
    return sorted(re.findall(r"\{\w+\}", text)), sorted(re.findall(r"</?\w+>", text)), commands, len(text) - len(text.lstrip())


@pytest.mark.parametrize("lang", MORE)
def test_every_sentence_is_translated(lang):
    words = MORE[lang]
    assert words.T.keys() == T.keys() and words.STATES.keys() == STATES.keys()
    assert set(words.TYPES) == {t[2] for _, types in PLATFORMS.values() for t in types} | {"Other website"}
    for key, text in words.T.items():
        assert shape(text) == shape(T[key][1]), key
        assert text.count("\n") == T[key][1].count("\n"), key
        assert not VIETNAMESE.search(text), key
    for button in ("no_btn", "claim_btn", "drop_btn"):  # câu hướng dẫn nhắc đúng chữ trên nút
        label = words.T[button].split(" ", 1)[1]
        assert label in words.T[{"no_btn": "guide", "claim_btn": "user_not_seen", "drop_btn": "cancel_how"}[button]], button


def test_languages_are_those_of_the_website():
    assert list(LANGS) == ["en", "zh", "vi", "ja", "fr", "ar", "km"]
    assert LANGS.keys() == FLAGS.keys() == IN_VIETNAMESE.keys() == MENUS.keys() == ABOUT.keys() - {""} == INTRO.keys() - {""}
    for code in LANGS:
        assert len(ABOUT[code]) <= 120 and len(INTRO[code]) <= 512 and all(len(text) <= 256 for _, text in MENUS[code]), code


def test_time_and_day():
    want = {
        "zh": ("2-14个工作日", "3天内", "1月2日"),
        "ja": ("2-14営業日", "3日以内", "1月2日"),
        "fr": ("2-14 jours ouvrés", "sous 3 jours", "02/01"),
        "ar": ("2-14 أيام عمل", "خلال 3 أيام", "02/01"),
        "km": ("2-14 ថ្ងៃធ្វើការ", "ក្នុងរយៈពេល 3 ថ្ងៃ", "02/01"),
    }
    for lang, (work, within, date) in want.items():
        assert (eta(lang, "2-14 ngày làm việc"), eta(lang, "trong vòng 3 ngày"), day(lang, 1798830000)) == (work, within, date)
        assert not VIETNAMESE.search(eta(lang, "24 giờ") + eta(lang, "1-2 tuần"))


@pytest.mark.parametrize("lang", LANGS)
def test_whole_order_in_one_language(tmp_path, lang):
    async def story(w):
        def read():
            text = w.seen(KH)
            for ok in ALLOWED:
                text = text.replace(ok, "")
            assert text and (lang == "vi" or not VIETNAMESE.search(text)), (lang, VIETNAMESE.search(text), text[:600])
            w.tg.calls.clear()

        await w.say(KH, "/start")
        await w.tap(KH, "l:" + lang)
        menus = [d for name, d in w.tg.calls if name == "setMyCommands"]
        assert MENUS[lang][1][1] in str(menus[0]["commands"])
        read()
        for button in ("all", "how:facebook", "how:serp:all", "how:telegram", "how", "lg", "h", "ol:0"):
            await w.tap(KH, button)
            read()
        for text in ("/guide", "/policy", "/contact", "/profile", "/search", "/cancel", "hello", "9999", "https://facebook.com"):
            await w.say(KH, text)
            read()
        await w.say(KH, GROUP)
        read()
        await w.tap(KH, "o:1001")
        read()
        await w.tap(ADMIN, "A:price:1001:0")
        await w.say(ADMIN, "200$, trong 3 ngày làm việc, BH 30 ngày")
        await w.bot.flush()
        assert ("5.200.000đ" if lang == "vi" else "$200") in w.seen(KH)
        read()
        for button in ("m:1001:bank", "m:1001:usdt", "o:1001", "c:1001:usdt:5200000", "o:1001"):
            await w.tap(KH, button)
            read()
        assert ("dùng tiếng " + IN_VIETNAMESE[lang] in await w.say(ADMIN, "1001")) == (lang != "vi")
        await w.tap(ADMIN, "A:got:1001:5200000")
        await w.bot.flush()
        read()
        await w.tap(KH, "o:1001")
        read()
        w.store.finish(1001, ADMIN)
        await w.bot.flush()
        read()
        for button in ("o:1001", "y:1001", "s:1001:5"):
            await w.tap(KH, button)
            read()
        await w.say(KH, GROUP)  # link còn bảo hành
        read()

    run(tmp_path, story, **PAY)


@pytest.mark.parametrize("code,lang", [("ja", "ja"), ("zh-hans", "zh"), ("km", "km"), ("vi", "vi"), ("de", "en"), ("fr-CA", "fr")])
def test_link_without_start_follows_telegram(tmp_path, code, lang):
    async def story(w):
        plain = w.user
        w.user = lambda uid: {**plain(uid), "language_code": code}
        await w.say(77, GROUP)
        assert w.store.user(77)["lang"] == lang

    run(tmp_path, story)


def test_start_asks_new_customers_only(tmp_path):
    async def story(w):
        picker = ["l:" + code for code in LANGS]
        await w.say(77, "/start")
        assert buttons_in(w, 77) == picker
        await w.tap(77, "l:ar")
        await w.say(77, "/start")
        assert buttons_in(w, 77) != picker and "مرحبًا" in w.seen(77)
        for lang in LANGS:  # từ web thì đúng ngôn ngữ đang xem, không hỏi lại
            uid = 100 + list(LANGS).index(lang)
            await w.say(uid, f"/start facebook_{lang}")
            assert w.store.user(uid)["lang"] == lang and "lg" in buttons_in(w, uid)

    run(tmp_path, story)


def test_menus_survive_a_dropped_connection(tmp_path, monkeypatch):
    """Mất một kết nối lúc khởi động thì gửi lại, không bỏ sót ngôn ngữ nào."""

    async def quick(_):
        pass

    async def story(w):
        done, failed = [], set()

        class Telegram:
            def __getattr__(self, name):
                async def call(*args, language_code=None):
                    if (name, language_code) not in failed:
                        failed.add((name, language_code))
                        raise NetworkError("rớt")
                    done.append((name, language_code))

                return call

        monkeypatch.setattr("mrbot.bot.asyncio.sleep", quick)
        await w.bot.introduce(Telegram())
        assert {code for name, code in done if name == "set_my_commands"} == set(LANGS) - {"en"} | {None}
        assert {code for name, code in done if name == "set_my_description"} == set(LANGS) | {None}
        assert len(done) == len(failed) == len(set(done))

    run(tmp_path, story)
