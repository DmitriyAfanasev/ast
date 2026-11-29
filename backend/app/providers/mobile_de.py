"""mobile.de listing access through the official Search API or public pages."""

import re
from urllib.parse import parse_qs, urlsplit

from app.domain.errors import InvalidListing
from app.domain.schemas import CarListing, CarSearchFilters
from app.parsers.base import mask_contacts
from app.parsers.mobile_de import validate_listing_url
from app.providers.base import Provider
from app.providers.public_marketplace import PublicMarketplaceProvider


class MobileDeProvider(PublicMarketplaceProvider):
    name = "mobile_de"
    country = "DE"
    currency = "EUR"

    def validate_url(self, url: str) -> str:
        return validate_listing_url(url)

    def listing_url(self, listing_id: str) -> str:
        if not re.fullmatch(r"[0-9]{1,20}", listing_id):
            raise InvalidListing("Некорректный идентификатор mobile.de")
        return f"https://suchen.mobile.de/fahrzeuge/details.html?id={listing_id}"


class MobileDeSearchApi:
    def __init__(self, api: Provider) -> None:
        self.api = api

    @staticmethod
    def marketplace_listing(car: CarListing) -> CarListing:
        return car.model_copy(
            update={
                "source": MobileDeProvider.name,
                "description_original": mask_contacts(car.description_original),
                "originals": {},
            }
        )

    async def search(self, filters: CarSearchFilters) -> list[CarListing]:
        german_filters = filters.model_copy(update={"countries": ["DE"]})
        return [self.marketplace_listing(car) for car in await self.api.search(german_filters)]

    async def get_listing(self, url: str) -> CarListing:
        canonical = validate_listing_url(url)
        listing_id = parse_qs(urlsplit(canonical).query)["id"][0]
        return self.marketplace_listing(await self.api.get_listing(listing_id))
