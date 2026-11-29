"""Public visible-page records; vehicle facts observed in the browser on 2026-11-26."""

from datetime import UTC, datetime
from unittest.mock import AsyncMock

import pytest
from app.core.config import Settings
from app.domain.schemas import CarSearchFilters
from app.parsers.avito import AvitoDocument, parse_avito_listing, validate_listing_url
from app.providers.avito import AvitoProvider
from app.providers.base import ProviderUnavailable
from app.services.imports import resolve_listing

URL = "https://www.avito.ru/smolensk/avtomobili/toyota_camry_2.5_at_2020_65_843_km_8446626664"
TITLE = "Toyota Camry 2.5 AT, 2020, 65 843 км"
TEXT = """Toyota Camry 2.5 AT, 2020, 65 843 км
2 790 000 ₽
Характеристики
Год выпуска: 2020
Пробег: 65 843 км
ПТС: Электронный
Владельцев по ПТС: 2
Состояние: Не битый
Модификация: 2.5 AT (181 л.с.)
Объём двигателя: 2.5 л
Тип двигателя: Бензин
Коробка передач: Автомат
Привод: Передний
Комплектация: Elegance Safety
Тип кузова: Седан
Цвет: Чёрный
Руль: Левый
Все характеристики
Скидки от дилера
Цена без скидки
2 790 000 ₽
Со всеми скидками
2 640 000 ₽
Расположение
Смоленск
Показать карту
Описание
Два ключа. Историю обслуживания уточнить.
Дополнительные опции
Управление климатом
Климат-контроль многозонный
Все опции
№ 8446626664 · сегодня
"""


def document(text=TEXT, url=URL, title=TITLE):
    return AvitoDocument(url=url, title=title, text=text)


def test_visible_facts_price_without_conditional_discount_and_provenance():
    car = parse_avito_listing(document())
    assert car.source == "avito" and car.external_id == "8446626664"
    assert (car.brand, car.model, car.year, car.mileage_km) == ("Toyota", "Camry", 2020, 65843)
    assert (car.price, car.currency, car.country) == (2790000, "RUB", "RU")
    assert (car.color, car.transmission, car.fuel_type, car.power_hp) == (
        "black",
        "automatic",
        "petrol",
        181,
    )
    assert car.engine_volume_cm3 is None  # Rounded 2.5 L does not prove exact displacement.
    assert car.extra["engine_volume_display"] == "2.5 л"
    assert car.extra["attributes"]["Владельцев по ПТС"] == "2"
    assert car.description_original == "Два ключа. Историю обслуживания уточнить."
    assert car.provenance["verification"] == "seller_claims_unverified"
    assert not car.demonstration


def test_avito_publication_comes_from_own_number_footer():
    car = parse_avito_listing(document(TEXT.replace("· сегодня", "· 25 октября 2026")))
    assert car.published_at == datetime(2026, 10, 25, tzinfo=UTC)
    car = parse_avito_listing(
        document(TEXT.replace("№ 8446626664 · сегодня", "") + "\n№ 1111111111 · сегодня")
    )
    assert car.published_at is None


def test_description_cannot_supply_missing_facts_and_contacts_are_masked():
    text = TEXT.replace("Пробег: 65 843 км\n", "").replace("Цвет: Чёрный\n", "")
    text = text.replace(
        "Два ключа.", "Пробег 1 км, цвет белый. +7 (999) 123-45-67 test@example.org"
    )
    car = parse_avito_listing(document(text))
    assert car.mileage_km == 65843  # Explicit title, never seller prose.
    assert car.color is None
    assert "999" not in car.description_original and "test@example.org" not in str(car.originals)
    assert "[телефон скрыт]" in car.description_original


def test_unconditional_price_is_required_when_header_is_discounted():
    car = parse_avito_listing(document(TEXT.replace("2 790 000 ₽", "от 2 640 000 ₽", 1)))
    assert car.price == 2790000
    with pytest.raises(ValueError, match="цен"):
        parse_avito_listing(document("Toyota Camry 2.5 AT, 2020, 65 843 км\nот 2 640 000 ₽"))


@pytest.mark.parametrize(
    "text", ["Доступ ограничен: проверка безопасности", "Объявление снято с публикации"]
)
def test_challenge_and_removed_listing_are_not_empty_success(text):
    with pytest.raises(ProviderUnavailable):
        parse_avito_listing(document(text))


@pytest.mark.parametrize(
    "url",
    [
        "http://www.avito.ru/moskva/avtomobili/car_1234567890",
        "https://www.avito.ru.evil.example/moskva/avtomobili/car_1234567890",
        "https://user:password@www.avito.ru/moskva/avtomobili/car_1234567890",
        "https://www.avito.ru:8443/moskva/avtomobili/car_1234567890",
        "https://www.avito.ru/moskva/kvartiry/car_1234567890",
        "https://www.avito.ru/moskva/avtomobili/../kvartiry/car_1234567890",
        "https://www.avito.ru/moskva/avtomobili/car_1234567890?url=https://evil.example",
    ],
)
def test_non_listing_and_unsafe_urls_are_rejected(url):
    with pytest.raises(ValueError):
        validate_listing_url(url)


def test_known_tracking_is_removed_and_both_public_hosts_are_supported():
    assert validate_listing_url(URL + "?context=abc&utm_source=test#gallery") == URL
    assert validate_listing_url(URL.replace("www.avito.ru", "avito.ru")) == URL


async def test_provider_filters_actual_detail_facts_and_stops_for_other_countries():
    browser = AsyncMock()
    browser.search.return_value = [
        document(),
        document(TEXT.replace("Цвет: Чёрный", "Цвет: Белый")),
    ]
    provider = AvitoProvider(browser=browser)
    cars = await provider.search(
        CarSearchFilters(
            brand="Toyota", model="Camry", year_from=2020, max_mileage_km=80000, color="чёрный"
        )
    )
    assert len(cars) == 1 and cars[0].color == "black"
    assert await provider.search(CarSearchFilters(countries=["DE"])) == []
    assert browser.search.await_count == 1


async def test_registry_and_import_route_use_avito_browser(monkeypatch):
    from app.providers.registry import get_provider

    browser = AsyncMock()
    browser.get_listing.return_value = document()
    monkeypatch.setattr(type(AvitoProvider().browser), "get_listing", browser.get_listing)
    settings = Settings(_env_file=None, llm_api_key="")
    listing = await resolve_listing(URL + "?context=example", settings)
    assert listing.source == "avito" and listing.external_id == "8446626664"
    browser.get_listing.assert_awaited_once_with(URL)
    assert isinstance(get_provider("avito"), AvitoProvider)


async def test_import_rejects_unsafe_avito_links_before_browser(monkeypatch):

    fetch = AsyncMock()
    monkeypatch.setattr(type(AvitoProvider().browser), "get_listing", fetch)
    with pytest.raises(ValueError):
        await resolve_listing(URL + "?redirect=http://127.0.0.1")
    fetch.assert_not_awaited()


async def test_search_rejects_foreign_price_filters_before_launching_browser():
    from app.domain.errors import InvalidProviderFilters

    browser = AsyncMock()
    with pytest.raises(InvalidProviderFilters):
        await AvitoProvider(browser=browser).search(
            CarSearchFilters(price_max=30000, currency="USD")
        )
    browser.search.assert_not_awaited()


def test_seller_description_cannot_override_asking_price():
    text = TEXT.replace("Цена без скидки\n2 790 000 ₽\n", "")
    text = text.replace("Два ключа.", "Цена без скидки\n1 ₽\nДва ключа.")
    assert parse_avito_listing(document(text)).price == 2790000


@pytest.mark.parametrize(
    "url",
    [
        "https://127.0.0.1/",
        "file:///etc/passwd",
        "https://avito.ru.evil.example/",
        "https://www.avito.ru:8443/",
        "https://localhost/",
        "http://www.avito.ru/",
    ],
)
def test_browser_blocks_external_and_local_destinations(url):
    from app.providers.avito_browser import allowed_browser_request

    assert not allowed_browser_request(url)


async def test_api_import_stores_avito_card_for_the_bot(client, monkeypatch):

    monkeypatch.setattr(
        type(AvitoProvider().browser), "get_listing", AsyncMock(return_value=document())
    )
    response = await client.post(
        "/api/v1/requests", json={"filters": {"brand": "Toyota", "model": "Camry"}}
    )
    rid = response.json()["id"]
    imported = await client.post(f"/api/v1/requests/{rid}/import", json={"url": URL})
    assert imported.status_code == 201, imported.text
    assert imported.json()["source"] == "avito"
    assert imported.json()["price"] == "2790000"
    cards = await client.get(f"/api/v1/requests/{rid}/listings")
    assert cards.status_code == 200
    assert cards.json()["items"][0]["source_url"] == URL


async def test_api_reports_avito_access_restriction_instead_of_fake_card(client, monkeypatch):

    monkeypatch.setattr(
        type(AvitoProvider().browser),
        "get_listing",
        AsyncMock(side_effect=ProviderUnavailable("Авито ограничил доступ")),
    )
    response = await client.post("/api/v1/requests", json={"filters": {}})
    rid = response.json()["id"]
    imported = await client.post(f"/api/v1/requests/{rid}/import", json={"url": URL})
    assert imported.status_code == 422
    assert "Авито" in imported.json()["detail"]


def test_security_challenge_is_not_automatically_retried(monkeypatch):
    from unittest.mock import Mock

    from app.providers.base import ProviderAccessRestricted
    from app.tasks import search

    monkeypatch.setattr(
        search,
        "run_source",
        AsyncMock(side_effect=ProviderAccessRestricted("Авито ограничил доступ")),
    )
    retry = Mock(side_effect=AssertionError("A security challenge must not be retried"))
    monkeypatch.setattr(search.search_source, "retry", retry)
    with pytest.raises(ProviderAccessRestricted):
        search.search_source.run("test-source-task")
    retry.assert_not_called()


async def test_search_creates_separate_source_tasks_for_both_sites(
    client, api_application, monkeypatch
):
    from app.tasks.publisher import CelerySearchPublisher

    monkeypatch.setattr(api_application.state.settings, "enabled_providers", "auto_ru,avito")
    publish = AsyncMock()
    monkeypatch.setattr(CelerySearchPublisher, "publish_search", publish)
    response = await client.post(
        "/api/v1/requests", json={"filters": {"brand": "Toyota", "model": "Camry"}}
    )
    rid = response.json()["id"]
    started = await client.post(f"/api/v1/requests/{rid}/search")
    assert started.status_code == 202
    detail = await client.get(f"/api/v1/requests/{rid}")
    assert {task["source"] for task in detail.json()["source_tasks"]} == {"auto_ru", "avito"}
    assert publish.await_count == 2


def test_avito_browser_settings_from_dotenv(tmp_path, monkeypatch):
    for key in (
        "AVITO_BROWSER_HEADLESS",
        "AVITO_BROWSER_EXECUTABLE_PATH",
        "AVITO_BROWSER_ACTION_TIMEOUT_MS",
    ):
        monkeypatch.delenv(key, raising=False)
    config = tmp_path / ".env"
    config.write_text(
        "AVITO_BROWSER_HEADLESS=false\n"
        "AVITO_BROWSER_EXECUTABLE_PATH=/opt/chrome\n"
        "AVITO_BROWSER_ACTION_TIMEOUT_MS=4500\n"
    )
    settings = Settings(_env_file=config)
    assert settings.avito_browser_headless is False
    assert settings.avito_browser_executable_path == "/opt/chrome"
    assert settings.avito_browser_action_timeout_ms == 4500
