import httpx

from app.domain.errors import InvalidListing, InvalidProviderFilters
from app.domain.schemas import CarListing, CarSearchFilters
from app.parsers.mobile import parse_mobile_ad, parse_mobile_response
from app.providers.base import ProviderAccessRestricted, ProviderUnavailable, matches


def validate_response(response: httpx.Response) -> None:
    if response.status_code in {401, 403, 429}:
        raise ProviderAccessRestricted(
            f"mobile API access restricted (HTTP {response.status_code})"
        )
    if response.status_code != 200:
        raise ProviderUnavailable(f"mobile API unavailable (HTTP {response.status_code})")
    if len(response.content) > 5_000_000:
        raise ProviderUnavailable("mobile response exceeds size limit")


class MobileProvider:
    name = "mobile"
    endpoint = "https://services.mobile.de/search-api/search"

    def __init__(
        self,
        *,
        mobile_api_username: str = "",
        mobile_api_password: str = "",
        enabled: bool = False,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self._username = mobile_api_username
        self._password = mobile_api_password
        self.enabled = enabled
        self._transport = transport

    async def search(self, filters: CarSearchFilters) -> list[CarListing]:
        if not self.enabled or not self._username or not self._password:
            raise ProviderUnavailable(
                "mobile requires explicit enablement and authorized API credentials"
            )
        if (
            filters.price_min is not None or filters.price_max is not None
        ) and filters.currency != "EUR":
            raise InvalidProviderFilters("mobile price filters require EUR")
        if filters.countries and filters.countries != ["DE"]:
            raise InvalidProviderFilters("this mobile adapter currently supports Germany only")
        params = {
            "page.size": str(filters.limit),
            "page.number": "1",
            "country": "DE",
            "classification": "refdata/classes/Car",
        }
        # mobile uses taxonomy keys, so make/model are post-filtered until an
        # authorized taxonomy mapping is supplied. No guessed search key IDs.
        for name, value in (
            ("firstRegistrationDate.min", f"{filters.year_min}-01" if filters.year_min else None),
            ("firstRegistrationDate.max", f"{filters.year_max}-12" if filters.year_max else None),
            ("mileage.max", filters.mileage_max),
            ("price.min", filters.price_min),
            ("price.max", filters.price_max),
        ):
            if value is not None:
                params[name] = str(value)
        async with httpx.AsyncClient(
            auth=httpx.BasicAuth(self._username, self._password),
            timeout=20,
            follow_redirects=False,
            trust_env=False,
            transport=self._transport,
        ) as client:
            try:
                response = await client.get(
                    self.endpoint,
                    params=params,
                    headers={"Accept": "application/vnd.de.mobile.api+json"},
                )
                validate_response(response)
                listings = parse_mobile_response(response.json())
            except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
                raise ProviderUnavailable(
                    "mobile API transport or response validation failed"
                ) from exc
        return [listing for listing in listings if matches(listing, filters)][: filters.limit]

    async def get_listing(self, listing_id: str) -> CarListing:

        if not self.enabled or not self._username or not self._password:
            raise ProviderUnavailable(
                "mobile requires explicit enablement and authorized API credentials"
            )
        if not listing_id.isascii() or not listing_id.isdigit() or len(listing_id) > 20:
            raise InvalidListing("mobile listing ID must be numeric")
        url = "https://services.mobile.de/search-api/ad/" + listing_id
        async with httpx.AsyncClient(
            auth=httpx.BasicAuth(self._username, self._password),
            timeout=20,
            follow_redirects=False,
            trust_env=False,
            transport=self._transport,
        ) as client:
            try:
                response = await client.get(
                    url, headers={"Accept": "application/vnd.de.mobile.api+json"}
                )
                validate_response(response)
                listing = parse_mobile_ad(response.json())
                if listing.external_id != listing_id:
                    raise ProviderUnavailable("mobile returned an unexpected listing ID")
                return listing
            except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
                raise ProviderUnavailable(
                    "mobile API transport or response validation failed"
                ) from exc


MobileDeProvider = MobileProvider
