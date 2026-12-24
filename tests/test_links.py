import json
from pathlib import Path

import pytest

from mrbot.catalog import PLATFORMS, type_name
from mrbot.links import find_links, recognise

CASES = [
    (link, want) for group in json.loads(Path(__file__).with_name("kieu_link.json").read_text("utf-8")).values() for link, want in group
]


def show(r):
    if r is None:
        return "không có link"
    if r.bad:
        return "từ chối"
    if r.short:
        return "mở link" + (f" {PLATFORMS[r.platform][0]}" if r.platform else "")
    return f"{PLATFORMS[r.platform][0]}: {' / '.join(type_name(r.platform, k) for k in r.may)}{'' if r.sure else ' ?'}"


@pytest.mark.parametrize("link,want", CASES)
def test_every_known_link(link, want):
    assert show(recognise(link)) == want


def test_tricky_text():
    assert find_links("x.com/a/status/1 và x.com/b/status/2") == ["x.com/a/status/1", "x.com/b/status/2"]
    assert recognise("https://facebook.com\\@evil.vn/groups/1").platform == "facebook"
    assert recognise("https://facebook.com/login/?next=https%3A%2F%2Fwww.facebook.com%2Fgroups%2F1").may == ["group"]
    assert recognise("http://[::1/a") is None
    assert recognise("https://x.com/" + "a" * 3000) is None
