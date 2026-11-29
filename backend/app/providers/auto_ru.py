"""Single-page public HTML adapter: no cookies, internal API, retries or fanout."""

import asyncio
import re

import httpx

from app.domain.errors import InvalidListing
from app.domain.schemas import CarListing, CarSearchFilters
from app.parsers.auto_ru import parse_auto_ru_html, validate_listing_url
from app.providers.base import ProviderUnavailable, matches

# Deliberately finite: unsupported taxonomy falls back to a broad public page
# and strict local filtering, rather than inventing routes/parameters.
SLUGS = {
    "bmw": {"x5": "x5", "x3": "x3", "x6": "x6"},
    "audi": {"q5": "q5", "q7": "q7", "a6": "a6"},
    "toyota": {"camry": "camry", "rav4": "rav_4", "land cruiser": "land_cruiser"},
    "kia": {},
    "hyundai": {},
    "volkswagen": {},
    "ford": {},
}


class AutoRuProvider:
    name = "auto_ru"

    def __init__(self, *, transport: httpx.AsyncBaseTransport | None = None):
        self._transport = transport
        self._urls: dict[str, str] = {}

    async def fetch_listings(self, url: str) -> list[CarListing]:
        try:
            async with asyncio.timeout(22):
                async with httpx.AsyncClient(
                    timeout=20,
                    follow_redirects=False,
                    trust_env=False,
                    transport=self._transport,
                    headers={
                        "Accept": "text/html",
                    },
                ) as client:
                    async with client.stream("GET", url) as response:
                        if response.status_code != 200:
                            raise ProviderUnavailable(
                                f"Auto.ru недоступен (HTTP {response.status_code}); "
                                "повторные запросы и обход ограничений не выполняются"
                            )
                        if "text/html" not in response.headers.get("content-type", "").lower():
                            raise ProviderUnavailable("Auto.ru вернул ответ вместо HTML")
                        body = bytearray()
                        async for chunk in response.aiter_bytes():
                            body.extend(chunk)
                            if len(body) > 3_000_000:
                                raise ProviderUnavailable(
                                    "HTML Auto.ru превышает допустимый размер"
                                )
                    html = body.decode("utf-8")
                    if re.search(
                        r"<title[^>]*>[^<]*(?:captcha|капч|доступ ограничен)"
                        r"|подтвердите, что вы не робот",
                        html,
                        re.I,
                    ):
                        raise ProviderUnavailable("Auto.ru запросил CAPTCHA; обход не выполняется")
                    listings = parse_auto_ru_html(html)
                    for listing in listings:
                        if listing.source_url is not None:
                            self._urls[listing.external_id] = listing.source_url
                    # Bound retained ID lookup state as well as network work.
                    while len(self._urls) > 200:
                        self._urls.pop(next(iter(self._urls)))
                    return listings
        except (httpx.HTTPError, TimeoutError, ValueError, UnicodeError) as exc:
            raise ProviderUnavailable(
                "Не удалось загрузить или разобрать публичный HTML Auto.ru"
            ) from exc

    async def search(self, filters: CarSearchFilters) -> list[CarListing]:
        if (
            filters.price_min is not None or filters.price_max is not None
        ) and not filters.currency:
            raise InvalidListing("currency is required with price filters")
        if filters.countries and "RU" not in filters.countries:
            return []
        path = "https://auto.ru/cars/"
        brand = (filters.make or "").casefold()
        if brand in SLUGS:
            path += brand.replace("-", "_") + "/"
            model = SLUGS[brand].get((filters.model or "").casefold())
            if model:
                path += model + "/"
        # robots.txt disallows query URLs: all ranges are post-filtered.
        listings = await self.fetch_listings(path + "all/")
        return [listing for listing in listings if matches(listing, filters)][: filters.limit]

    async def get_listing_by_url(self, url: str) -> CarListing:
        url = validate_listing_url(url)
        listings = await self.fetch_listings(url)
        for listing in listings:
            if listing.source_url == url:
                return listing
        raise ProviderUnavailable("Auto.ru не вернул объявление по указанной ссылке")

    async def get_listing(self, listing_id: str) -> CarListing:
        if not re.fullmatch(r"[0-9]{8,16}-[a-zA-Z0-9]{6,32}", listing_id):
            raise InvalidListing("Некорректный идентификатор Auto.ru")
        url = self._urls.get(listing_id)
        if url is None:
            raise ProviderUnavailable(
                "Для импорта Auto.ru нужна полная ссылка: используйте get_listing_by_url(url)"
            )
        return await self.get_listing_by_url(url)
