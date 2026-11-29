"""Synthetic listings for isolated tests only; never registered by the application."""

from app.domain.schemas import CarListing, CarSearchFilters
from app.providers.base import matches


class FixtureProvider:
    name = "fixture"

    async def search(self, filters: CarSearchFilters) -> list[CarListing]:
        records = [
            ("DE", "EUR", "33000"),
            ("KR", "KRW", "45000000"),
            ("AE", "AED", "125000"),
            ("US", "USD", "36000"),
            ("RU", "RUB", "3900000"),
        ]
        listings = []
        for country, currency, price in records:
            for year in (2020, 2022, 2024):
                listings.append(
                    CarListing(
                        source="fixture",
                        external_id=f"demo-{country.lower()}-x5-{year}",
                        brand="BMW",
                        model="X5",
                        title=f"DEMO BMW X5 {year}",
                        year=year,
                        mileage_km=25000 + (2024 - year) * 12000,
                        price=price,
                        currency=currency,
                        country=country,
                        fuel_type="diesel",
                        transmission="automatic",
                        color="black",
                        engine_volume_cm3=2993,
                        power_hp="249",
                        demonstration=True,
                        freshness="demonstration",
                        description_original="Synthetic BMW X5 fixture; not for sale.",
                        description_ru=(
                            "Демонстрационный BMW X5. Не является реальным предложением продавца."
                        ),
                        provenance={
                            "method": "synthetic_fixture",
                            "verification": "demonstration",
                            "photo": "local proposal placeholder; no vehicle photograph available",
                        },
                        originals={"fixture_version": 2, "country": country, "year": year},
                    )
                )
        return [listing for listing in listings if matches(listing, filters)][: filters.limit]

    async def get_listing(self, listing_id: str) -> CarListing:
        from app.providers.base import ProviderUnavailable

        for listing in await self.search(CarSearchFilters(limit=100)):
            if listing.external_id == listing_id:
                return listing
        raise ProviderUnavailable("unknown fixture listing")
