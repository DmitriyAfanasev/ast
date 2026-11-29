"""Common application contract for public browser-backed foreign marketplaces."""

from datetime import UTC, datetime
from typing import Protocol

from app.domain.errors import InvalidProviderFilters
from app.domain.publication import publication_sort_key
from app.domain.schemas import CarListing, CarSearchFilters
from app.providers.base import ProviderUnavailable, matches


class MarketplaceBrowser(Protocol):
    async def search(self, filters: CarSearchFilters) -> list[CarListing]: ...

    async def get_listing(self, url: str) -> CarListing: ...


class PublicMarketplaceProvider:
    name: str
    country: str
    currency: str
    search_timeout_seconds = 120

    def __init__(self, *, browser: MarketplaceBrowser | None = None) -> None:
        if browser is None:
            from app.providers.public_browser import PlaywrightMarketplaceBrowser

            browser = PlaywrightMarketplaceBrowser(self.name)
        self.browser = browser

    def validate_url(self, url: str) -> str:
        raise NotImplementedError

    def listing_url(self, listing_id: str) -> str:
        raise NotImplementedError

    async def search(self, filters: CarSearchFilters) -> list[CarListing]:
        if filters.countries and self.country not in filters.countries:
            return []
        if (
            filters.price_min is not None or filters.price_max is not None
        ) and filters.currency != self.currency:
            raise InvalidProviderFilters(f"Для фильтра цены {self.name} укажите {self.currency}")
        try:
            listings = await self.browser.search(filters)
            listings = [
                car for car in listings if car.source == self.name and matches(car, filters)
            ]
        except ValueError as exc:
            raise ProviderUnavailable(
                f"Не удалось разобрать публичные объявления {self.name}"
            ) from exc
        now = datetime.now(UTC)
        listings.sort(key=lambda car: publication_sort_key(car.published_at, now=now))
        return listings[: filters.limit]

    async def get_listing_by_url(self, url: str) -> CarListing:
        url = self.validate_url(url)
        try:
            listing = await self.browser.get_listing(url)
        except ValueError as exc:
            raise ProviderUnavailable(
                f"Не удалось разобрать публичную карточку {self.name}"
            ) from exc
        if listing.source != self.name or listing.source_url != url:
            raise ProviderUnavailable(f"{self.name} вернул другое объявление")
        return listing

    async def get_listing(self, listing_id: str) -> CarListing:
        return await self.get_listing_by_url(self.listing_url(listing_id))
