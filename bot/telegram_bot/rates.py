"""Official Bank of Russia daily rates, for reference in the bot."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from xml.etree import ElementTree

import httpx
from aiogram.types import Message

CBR_URL = "https://www.cbr.ru/scripts/XML_daily.asp"


def format_rates(content: bytes) -> str:
    root = ElementTree.fromstring(content)
    rate_date = datetime.strptime(root.attrib["Date"], "%d.%m.%Y").date()
    lines = []
    for currency in root.findall("Valute"):
        code = currency.findtext("CharCode")
        nominal = int(currency.findtext("Nominal", ""))
        value = Decimal(currency.findtext("Value", "").replace(",", "."))
        if not code or nominal < 1 or not value.is_finite() or value <= 0:
            raise ValueError("Invalid exchange rate")
        lines.append(f"{nominal} {code} = {value:f} ₽".replace(".", ","))
    if not lines:
        raise ValueError("Missing exchange rates")
    return f"Официальные курсы Банка России на {rate_date:%d.%m.%Y}\n\n" + "\n".join(lines)


async def show_rates(message: Message) -> None:
    today = datetime.now(timezone(timedelta(hours=3))).strftime("%d/%m/%Y")
    try:
        async with httpx.AsyncClient(timeout=8, trust_env=False) as client:
            response = await client.get(CBR_URL, params={"date_req": today})
            response.raise_for_status()
        text = format_rates(response.content)
    except (httpx.HTTPError, ElementTree.ParseError, KeyError, ValueError, InvalidOperation):
        text = "Не удалось получить курсы Банка России. Попробуйте /rates позже."
    await message.answer(text)
