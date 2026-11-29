from unittest.mock import AsyncMock

import httpx
from bot.tests.helpers import click

from telegram_bot import rates
from telegram_bot.workflows import show_home


async def test_rates_from_menu_preserve_date_nominal_and_decimal(harness, monkeypatch):
    _, session, state, message, _, _ = harness
    await show_home(message, state)
    xml = b"""<ValCurs Date="20.11.2026"><Valute><CharCode>KRW</CharCode>
        <Nominal>1000</Nominal><Value>63,0123</Value></Valute></ValCurs>"""
    get = AsyncMock(
        return_value=httpx.Response(200, content=xml, request=httpx.Request("GET", rates.CBR_URL))
    )
    monkeypatch.setattr(httpx.AsyncClient, "get", get)
    await click(harness, "rates")
    text = session.calls[-1].text
    assert "20.11.2026" in text and "1000 KRW = 63,0123 ₽" in text
    assert get.call_args.args == (rates.CBR_URL,)
    assert "date_req" in get.call_args.kwargs["params"]


async def test_rates_unavailable(harness, monkeypatch):
    _, session, _, message, _, _ = harness
    monkeypatch.setattr(
        httpx.AsyncClient, "get", AsyncMock(side_effect=httpx.ConnectTimeout("timeout"))
    )
    await rates.show_rates(message)
    assert "/rates позже" in session.calls[-1].text
