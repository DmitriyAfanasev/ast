from decimal import Decimal

import pytest
from app.domain.schemas import CarSearchFilters
from app.parsers.normalization import parse_decimal
from app.pricing.engine import PricingEngine
from app.providers.base import ProviderUnavailable
from app.providers.registry import get_provider
from pydantic import ValidationError

from backend.tests.helpers import FixtureProvider


async def test_fixture_bmw_x5_filters_and_demonstration_labels():
    cars = await FixtureProvider().search(
        CarSearchFilters(
            brand="BMW",
            model="X5",
            countries=["de", "DE"],
            year_from=2022,
            max_mileage_km=50000,
        )
    )
    assert cars
    assert all(
        car.brand == "BMW"
        and car.model == "X5"
        and car.country == "DE"
        and car.year >= 2022
        and car.mileage_km <= 50000
        for car in cars
    )
    assert all(car.demonstration and car.freshness == "demonstration" for car in cars)


async def test_price_estimate_matches_detailed_sum_without_float_rounding():
    car = (await FixtureProvider().search(CarSearchFilters(countries=["DE"])))[0]
    estimate = PricingEngine().calculate(car, "estimate")
    detailed = PricingEngine().calculate(car, "detailed")
    assert estimate.total_rub == detailed.total_rub
    assert detailed.total_rub == sum(line.amount for line in detailed.lines)
    assert all(isinstance(line.amount, Decimal) for line in detailed.lines)
    assert detailed.assumptions and detailed.warnings and detailed.demonstration


@pytest.mark.parametrize("value", [True, "NaN", "Infinity", "1.234,56"])
def test_monetary_normalization_rejects_ambiguous_or_nonfinite_values(value):
    with pytest.raises(ValueError):
        parse_decimal(value)


@pytest.mark.parametrize(
    "values",
    [
        {"year_from": 2025, "year_to": 2020},
        {"price_min": 20, "price_max": 10},
        {"countries": ["Germany"]},
        {"budget_rub": -1},
    ],
)
def test_invalid_filters_are_rejected(values):
    with pytest.raises(ValidationError):
        CarSearchFilters(**values)


async def test_unavailable_provider_does_not_return_fake_success():
    with pytest.raises(ProviderUnavailable):
        await get_provider("autoscout24").search(CarSearchFilters())


async def test_missing_critical_attributes_are_explicit_calculation_warnings():
    car = (await FixtureProvider().search(CarSearchFilters()))[0]
    for field in ("year", "engine_volume_cm3", "power_hp", "fuel_type"):
        setattr(car, field, None)
    result = PricingEngine().calculate(car)
    assert set(result.assumptions["missing_attributes"]) == {
        "year",
        "engine_volume_cm3",
        "power_hp",
        "fuel_type",
    }
    for label in ("год выпуска", "точный объём двигателя", "мощность", "тип топлива"):
        assert any(label in warning for warning in result.warnings)
    assert result.demonstration


@pytest.mark.parametrize("rate", [Decimal("0"), Decimal("-1"), Decimal("NaN")])
async def test_invalid_exchange_rates_cannot_produce_plausible_total(rate):
    from app.pricing.engine import PricingPolicy

    car = (await FixtureProvider().search(CarSearchFilters(countries=["DE"])))[0]
    with pytest.raises(ValueError, match="finite|positive"):
        PricingEngine(PricingPolicy(exchange_rates={"EUR": rate})).calculate(car)


def test_runtime_registry_excludes_synthetic_provider():
    from importlib.util import find_spec

    from app.core.config import Settings
    from app.providers.auto_ru import AutoRuProvider
    from app.providers.registry import ProviderRegistry

    registry = ProviderRegistry()
    assert "mock" not in registry.list_providers()
    assert "fixture" not in registry.list_providers()
    assert find_spec("app.providers.mock") is None
    assert (
        Settings.model_fields["enabled_providers"].default
        == "auto_ru,avito,drom,encar,mobile_de,iseecars,bobaedream,kufar,auto_ge,carsensor"
    )
    assert isinstance(registry.get_provider("auto_ru"), AutoRuProvider)
    with pytest.raises(ProviderUnavailable, match="synthetic runtime provider removed"):
        get_provider("mock")
