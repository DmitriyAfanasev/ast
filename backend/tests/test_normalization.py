import json
from decimal import Decimal
from pathlib import Path

import pytest
from app.parsers.mobile import parse_mobile_response
from app.parsers.normalization import normalize_listing


@pytest.fixture
def mobile_payload():
    return json.loads((Path(__file__).parent / "fixtures/mobile_search.json").read_text())


def test_mobile_structured_fixture_preserves_units_provenance_and_originals(mobile_payload):
    car = parse_mobile_response(mobile_payload)[0]
    assert (car.brand, car.model, car.country, car.currency) == ("BMW", "X5", "DE", "EUR")
    assert car.price == Decimal("43990.50")
    assert car.year == 2022 and car.mileage_km == 42000
    assert car.engine_volume_cm3 == 2993 and car.power_kw == Decimal("183")
    assert car.power_hp == Decimal("248.81")
    assert car.originals == mobile_payload["ads"][0]
    assert car.provenance["verification"] == "seller_claims_unverified"
    assert car.source_updated_at.tzinfo is not None
    assert car.source == "mobile" and not car.demonstration


def test_normalization_keeps_unknown_fields_and_does_not_mutate_input():
    raw = {
        "id": "one",
        "make": "BMW",
        "model": "X5",
        "country": "germany",
        "currency": "eur",
        "price_amount": "12000.25",
        "mileage": 52000,
        "custom_seller_field": {"condition": "claimed good"},
    }
    car = normalize_listing(raw, source="fixture")
    assert car.price == Decimal("12000.25")
    assert car.country == "DE" and car.currency == "EUR"
    assert car.originals == raw
    assert car.extra["custom_seller_field"] == raw["custom_seller_field"]
    car.originals["custom_seller_field"]["condition"] = "changed"
    assert raw["custom_seller_field"]["condition"] == "claimed good"
    assert "id" in raw and "external_id" not in raw


@pytest.mark.parametrize("payload", [{}, {"ads": {}}, {"ads": None}])
def test_mobile_malformed_response_fails_visibly(payload):
    with pytest.raises(ValueError):
        parse_mobile_response(payload)


def test_mobile_missing_price_is_not_silently_zero(mobile_payload):
    mobile_payload["ads"][0]["price"].pop("consumerPriceGross")
    with pytest.raises(ValueError):
        parse_mobile_response(mobile_payload)
