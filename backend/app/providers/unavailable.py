from app.domain.schemas import CarListing, CarSearchFilters
from app.providers.base import ProviderUnavailable


class UnavailableProvider:
    def __init__(self, name: str, reason: str) -> None:
        self.name, self.reason = name, reason

    async def search(self, filters: CarSearchFilters) -> list[CarListing]:
        raise ProviderUnavailable(f"{self.name}: {self.reason}; no scraping is performed")

    async def get_listing(self, listing_id: str) -> CarListing:
        raise ProviderUnavailable(f"{self.name}: {self.reason}; no scraping is performed")
