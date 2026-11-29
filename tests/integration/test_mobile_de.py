"""Live contract for an authorized mobile.de Search API account."""

import asyncio
import random
from time import monotonic

import pytest
from app.core.config import get_settings
from app.domain.schemas import CarSearchFilters
from app.providers.registry import configured_mobile_de


async def test_mobile_de_search_and_three_listing_details():
    settings = get_settings()
    if not (
        settings.mobile_enabled and settings.mobile_api_username and settings.mobile_api_password
    ):
        pytest.skip("Set MOBILE_API_ENABLED and the mobile.de Search API credentials")
    provider = configured_mobile_de(
        settings.mobile_api_username, settings.mobile_api_password, settings.mobile_enabled
    )
    started = monotonic()
    results = await provider.search(CarSearchFilters(countries=["DE"], limit=8))
    assert monotonic() - started < 40
    ids = list(dict.fromkeys(listing.external_id for listing in results))
    assert len(ids) >= 5
    for listing_id in random.sample(ids, 3):
        await asyncio.sleep(21)
        listing = await provider.get_listing_by_url(provider.listing_url(listing_id))
        assert listing.external_id == listing_id
        assert listing.source == "mobile_de" and listing.price > 0
        assert listing.provenance["method"] == "authorized_api"
