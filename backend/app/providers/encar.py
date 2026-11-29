import re

from app.domain.errors import InvalidListing
from app.parsers.encar import validate_listing_url
from app.providers.public_marketplace import PublicMarketplaceProvider


class EncarProvider(PublicMarketplaceProvider):
    name = "encar"
    country = "KR"
    currency = "KRW"

    def validate_url(self, url: str) -> str:
        return validate_listing_url(url)

    def listing_url(self, listing_id: str) -> str:
        if not re.fullmatch(r"[0-9]{6,12}", listing_id):
            raise InvalidListing("Некорректный идентификатор Encar")
        return f"https://fem.encar.com/cars/detail/{listing_id}"
