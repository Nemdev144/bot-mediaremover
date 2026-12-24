import asyncio

import httpx
import pytest

from mrbot.opener import can_open, identify


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/",
        "https://bit.ly:8090/x",
        "file:///etc/passwd",
        "https://bit.ly.evil.vn/x",
        "https://evil.vn/bit.ly",
        "https://bit.ly@evil.vn/x",
        "https://facebook.com/abc",
    ],
)
def test_never_opens_other_addresses(url):
    assert not can_open(url)


def test_stops_at_a_strange_port():
    asked = []

    def web(request):
        asked.append(str(request.url))
        return httpx.Response(302, headers={"location": "https://bit.ly:8090/secret"})

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(web)) as client:
            return await identify("https://bit.ly/abc", client)

    assert asyncio.run(go()).short and asked == ["https://bit.ly/abc"]
