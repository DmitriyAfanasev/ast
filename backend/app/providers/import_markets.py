"""Read a bounded public search page or a single vehicle page on a fixed origin."""

import asyncio
import re

import httpx

from app.domain.errors import InvalidListing, InvalidProviderFilters
from app.domain.schemas import CarListing, CarSearchFilters
from app.parsers.import_markets.auto_ge import AutoGe
from app.parsers.import_markets.base import Market
from app.parsers.import_markets.bobaedream import Bobaedream
from app.parsers.import_markets.carsensor import Carsensor
from app.parsers.import_markets.iseecars import ISeeCars
from app.parsers.import_markets.kufar import Kufar
from app.providers.base import (
    ProviderAccessRestricted,
    ProviderRequestRejected,
    ProviderUnavailable,
    matches,
)

MARKETS: dict[str, Market] = {
    market.name: market for market in (ISeeCars(), Bobaedream(), Kufar(), AutoGe(), Carsensor())
}
MARKET_HOSTS = {market.host: market.name for market in MARKETS.values()}


class ImportMarketProvider:
    search_timeout_seconds = 60

    def __init__(self, name: str, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.market = MARKETS[name]
        self.name = self.market.name
        self.transport = transport
        self.urls: dict[str, str] = {}

    def validate_url(self, url: str) -> str:
        return self.market.link(url)[0]

    async def _read(self, url: str, *, detail: bool = False) -> list[CarListing]:
        try:
            async with (
                asyncio.timeout(28),
                httpx.AsyncClient(
                    timeout=25, trust_env=False, follow_redirects=False, transport=self.transport
                ) as client,
                client.stream("GET", url, headers={"Accept": "text/html"}) as response,
            ):
                status = response.status_code
                if status in {401, 403, 429, 439, 468}:
                    raise ProviderAccessRestricted(f"{self.name}: доступ ограничен (HTTP {status})")
                if 400 <= status < 500:
                    raise ProviderRequestRejected(f"{self.name}: HTTP {status}", status_code=status)
                if (
                    status != 200
                    or "text/html" not in response.headers.get("content-type", "").lower()
                ):
                    raise ProviderUnavailable(
                        f"{self.name}: ожидалась страница HTML (HTTP {status})"
                    )
                body = bytearray()
                async for chunk in response.aiter_bytes(chunk_size=65536):
                    body.extend(chunk)
                    if len(body) > 4_000_000:
                        raise ProviderUnavailable(f"{self.name}: превышен лимит размера страницы")
                if re.search(
                    rb"<title[^>]*>\s*(?:just a moment|attention required|access denied|"
                    rb"checking browser|captcha)",
                    body[:32000],
                    re.I,
                ):
                    raise ProviderAccessRestricted(
                        f"{self.name}: площадка запросила проверку доступа"
                    )
                html = (
                    body.decode(response.charset_encoding)
                    if response.charset_encoding
                    else bytes(body)
                )
                return self.market.parse(html, url if detail else None)
        except (ValueError, KeyError, TypeError, LookupError, TimeoutError, httpx.HTTPError) as exc:
            raise ProviderUnavailable(
                f"{self.name}: не удалось прочитать объявление или выдачу"
            ) from exc

    async def search(self, filters: CarSearchFilters) -> list[CarListing]:
        if filters.countries and self.market.country not in filters.countries:
            return []
        if (
            filters.price_min is not None or filters.price_max is not None
        ) and not filters.currency:
            raise InvalidProviderFilters("currency is required with price filters")
        url = self.market.search_url(filters)
        try:
            listings = await self._read(url)
        except ProviderRequestRejected as exc:
            base = self.market.origin + self.market.search_path
            if exc.status_code != 404 or url == base:
                raise
            listings = await self._read(base)
        result = [car for car in listings if matches(car, filters)][: filters.limit]
        for car in result:
            if car.source_url:
                self.urls[car.external_id] = car.source_url
        while len(self.urls) > 200:
            self.urls.pop(next(iter(self.urls)))
        return result

    async def get_listing_by_url(self, url: str) -> CarListing:
        canonical = self.validate_url(url)
        (listing,) = await self._read(canonical, detail=True)
        return listing

    async def get_listing(self, listing_id: str) -> CarListing:
        paths = {
            "iseecars": "/cars-for-sale?id={}",
            "bobaedream": "/cyber/CyberCar_view.php?no={}",
            "kufar": "/vi/cars/{}",
            "carsensor": "/usedcar/detail/{}/index.html",
        }
        url = self.urls.get(listing_id)
        if url is None and self.name in paths:
            url = self.market.origin + paths[self.name].format(listing_id)
            if self.market.link(url)[1] != listing_id:
                raise InvalidListing(f"{self.name}: некорректный ID")
        if url is None:
            raise InvalidListing(f"{self.name}: для импорта нужна полная ссылка на объявление")
        return await self.get_listing_by_url(url)
