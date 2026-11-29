from decimal import Decimal

import pytest
from app.domain.schemas import CarListing
from app.providers.auto_ru import AutoRuProvider
from app.services.imports import resolve_listing


async def test_auto_ru_import_uses_fixed_provider_without_mock_fallback(monkeypatch):
    url = "https://auto.ru/cars/used/sale/bmw/x5/1234567890-abcdef12/"
    calls = []

    async def get(self, value):
        calls.append(value)
        return CarListing(
            source="auto_ru",
            external_id="1234567890-abcdef12",
            source_url=value,
            brand="BMW",
            model="X5",
            country="RU",
            currency="RUB",
            price=Decimal("3000000"),
        )

    monkeypatch.setattr(AutoRuProvider, "get_listing_by_url", get)
    listing = await resolve_listing(url)
    assert calls == [url]
    assert listing.source == "auto_ru" and listing.demonstration is False


@pytest.mark.parametrize(
    "url",
    [
        "https://127.0.0.1/car",
        "https://auto.ru.evil.example/car",
        "http://auto.ru/car",
        "https://user:password@auto.ru/car",
    ],
)
async def test_import_rejects_unsafe_hosts_before_fetch(url):
    with pytest.raises(ValueError):
        await resolve_listing(url)
