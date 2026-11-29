from app.domain.schemas import CarListing, CarSearchFilters
from telegram_bot.forms import MANUAL, parse_field

from backend.tests.helpers import FixtureProvider


async def test_russian_bot_answers_find_demo_x5():
    answers = {
        "brand": "бмв",
        "model": "x5",
        "countries": "DE, KR",
        "budget_rub": "8 000 000",
        "year_from": "2020",
        "year_to": "2024",
        "max_mileage_km": "100 000",
        "fuel_type": "дизель",
        "transmission": "автомат",
        "color": "чёрный",
    }
    values = {key: parse_field(key, value) for key, value in answers.items()}
    cars = await FixtureProvider().search(CarSearchFilters.model_validate(values))
    assert len(cars) == 6
    assert all(car.brand == "BMW" and car.model == "X5" and car.color == "black" for car in cars)


def test_manual_bot_answers_validate_as_backend_listing():
    answers = {
        "brand": "BMW",
        "model": "X5",
        "price": "33 000",
        "currency": "EUR",
        "country": "DE",
        "year": "2022",
        "fuel_type": "дизель",
        "description": "История обслуживания неизвестна",
    }
    values = {key: parse_field(key, answers[key]) for key, _, _ in MANUAL if key in answers}
    listing = CarListing.model_validate(
        {"source": "manual", "external_id": "manual-test", **values}
    )
    assert listing.fuel_type == "diesel"
    assert listing.description_original == answers["description"]
    assert listing.vin is None


def test_standalone_bot_role_and_search_state_values_match_backend():
    from app.domain.enums import SearchStatus as BackendSearchStatus
    from app.domain.enums import UserRole as BackendUserRole
    from telegram_bot.contracts import SearchStatus as BotSearchStatus
    from telegram_bot.contracts import UserRole as BotUserRole

    assert {role.value for role in BackendUserRole} == {role.value for role in BotUserRole}
    assert {state.value for state in BackendSearchStatus} == {
        state.value for state in BotSearchStatus
    }
