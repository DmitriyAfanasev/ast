import json
from datetime import UTC, datetime
from unittest.mock import AsyncMock

import httpx
import pytest
from app.domain.schemas import CarSearchFilters
from app.parsers.drom import parse_drom_html, validate_listing_url
from app.providers.base import ProviderAccessRestricted, ProviderUnavailable
from app.providers.drom import DromProvider

URL = "https://auto.drom.ru/novosibirsk/toyota/camry/116283061.html"
PHOTO = "https://s12.auto.drom.ru/photo/v2/example/gen600.jpg"


def vehicle(**changes):
    record = {
        "@type": "Car",
        "name": "Toyota Camry",
        "brand": {"@type": "Brand", "name": "Toyota"},
        "model": "Camry",
        "vehicleModelDate": "2025",
        "offers": {"@type": "Offer", "url": URL, "price": 4000000, "priceCurrency": "RUB"},
        "mileageFromOdometer": {"value": "8912", "unitCode": "KMT"},
        "image": {"@type": "ImageObject", "url": PHOTO},
        "vehicleIdentificationNumber": "528**************",
    }
    return record | changes


def ld(record):
    return '<script type="application/ld+json">' + json.dumps(record) + "</script>"


# Synthetic, sanitized fragments following public DOM inspected 2026-11-26.
SPECS = """<h1 data-ftid="page-title">Toyota Camry, 2025</h1>
<table data-ftid="bulletin-specifications">
<tr><th data-ftid="property">Двигатель</th>
<td data-ftid="value">бензин, 2.0 л, гибрид</td></tr>
<tr><th data-ftid="property">Мощность</th>
<td data-ftid="value">152 л.с., <button>налог</button></td></tr>
<tr><th data-ftid="property">Коробка передач</th><td data-ftid="value">вариатор</td></tr>
<tr><th data-ftid="property">Цвет</th><td data-ftid="value">черный</td></tr>
<tr><th data-ftid="property">Владельцы</th><td data-ftid="value">1</td></tr>
</table>
<div data-ftid="bulletin-description"><span data-ftid="value">Сервисная история.
+7 (999) 123-45-67 test@example.org</span></div>
<div data-ftid="bull-page_bull-gallery_thumbnails">
<a href="https://s12.auto.drom.ru/photo/v2/example/gen1200.jpg">Фото</a></div>"""
SEARCH_SPECS = f'''<div data-ftid="bulls-list_bull">
<a data-ftid="bull_title" href="{URL}">Toyota Camry, 2025</a>
<div data-ftid="component_inline-bull-description">2.0 л (152 л.с.),
гибрид, вариатор, передний, 8 912 км</div></div>'''


def test_detail_normalizes_visible_facts_without_inventing_displacement_or_vin():
    (car,) = parse_drom_html(ld(vehicle()) + SPECS, page_url=URL)
    assert (car.source, car.external_id, car.source_url) == ("drom", "116283061", URL)
    assert (car.brand, car.model, car.year, car.mileage_km) == ("Toyota", "Camry", 2025, 8912)
    assert (car.price, car.currency, car.country) == (4000000, "RUB", "RU")
    assert (car.fuel_type, car.transmission, car.color, car.power_hp) == (
        "hybrid",
        "cvt",
        "black",
        152,
    )
    assert car.engine_volume_cm3 is None and car.vin is None
    assert car.extra["engine_volume_display"] == "2,0 л"
    assert car.extra["attributes"]["Владельцы"] == "1"
    assert car.photos == [PHOTO.replace("gen600", "gen1200")]
    assert "test@example.org" not in car.description_original
    assert "999" not in car.description_original
    assert car.provenance["verification"] == "seller_claims_unverified"
    assert not car.demonstration


def test_search_deduplicates_offers_and_cars_and_uses_card_facts():
    aggregate = {
        "@type": "Product",
        "offers": {
            "@type": "AggregateOffer",
            "offers": [vehicle()["offers"]],
        },
    }
    (car,) = parse_drom_html(ld(aggregate) + ld(vehicle()) + SEARCH_SPECS)
    assert (car.year, car.mileage_km, car.power_hp, car.transmission) == (2025, 8912, 152, "cvt")
    assert car.description_original == "" and car.color is None


def test_detail_facts_do_not_leak_into_recommendations():
    other = vehicle(offers=vehicle()["offers"] | {"url": URL.replace("116283061", "116283062")})
    primary, recommendation = parse_drom_html(ld(vehicle()) + ld(other) + SPECS, page_url=URL)
    assert primary.color == "black"
    assert recommendation.color is None and recommendation.description_original == ""


def test_power_without_displacement_does_not_become_liters():
    (car,) = parse_drom_html(
        ld(vehicle()) + SPECS.replace("бензин, 2.0 л, гибрид", "электро"), page_url=URL
    )
    assert car.power_hp == 152
    assert car.engine_volume_cm3 is None
    assert "engine_volume_display" not in car.extra


def test_missing_facts_stay_unknown_and_hidden_facts_are_ignored():
    (car,) = parse_drom_html(
        ld(vehicle(vehicleModelDate=None, mileageFromOdometer=None))
        + "<div hidden>"
        + SPECS
        + "</div>",
        page_url=URL,
    )
    assert car.year is None and car.mileage_km is None
    assert car.color is None and car.power_hp is None
    assert car.description_original == ""


def test_empty_search_is_distinguished_from_unknown_or_broken_markup():
    assert parse_drom_html(ld({"@type": "AggregateOffer", "offers": []})) == []
    for html in (
        "<html>layout changed</html>",
        ld(vehicle(offers={})),
        ld(
            {
                "@type": "AggregateOffer",
                "offers": [{"@type": "Offer", "price": 1}],
            }
        ),
    ):
        with pytest.raises(ValueError):
            parse_drom_html(html)


@pytest.mark.parametrize(
    "url",
    [
        URL.replace("https:", "http:"),
        URL.replace("auto.drom.ru", "auto.drom.ru.evil.example"),
        URL.replace("auto.drom.ru", "127.0.0.1"),
        URL.replace("auto.drom.ru", "user@auto.drom.ru"),
        URL.replace("auto.drom.ru", "auto.drom.ru:8443"),
        URL.replace("/toyota/", "/../"),
        URL + "?redirect=https://evil.example",
        URL.replace("/116283061.html", "/"),
        "https://baza.drom.ru/toyota/camry/116283061.html",
    ],
)
def test_unsafe_urls_are_rejected(url):
    with pytest.raises(ValueError):
        validate_listing_url(url)


def test_legacy_city_url_and_tracking_parameters():
    legacy = "https://novosibirsk.drom.ru/toyota/camry/116283061.html"
    assert validate_listing_url(legacy + "?utm_source=share#photos") == URL


async def test_provider_filters_one_page_and_imports_known_id():
    calls = []

    def reply(request):
        calls.append(request)
        return httpx.Response(
            200,
            headers={"Content-Type": "text/html"},
            text=ld(vehicle()) + (SPECS if request.url.path.endswith(".html") else SEARCH_SPECS),
        )

    p = DromProvider(transport=httpx.MockTransport(reply))
    cars = await p.search(
        CarSearchFilters(
            brand="Toyota",
            model="Camry",
            year_from=2020,
            max_mileage_km=10000,
            transmission="cvt",
            fuel_type="hybrid",
            limit=1,
        )
    )
    assert len(cars) == 1 and len(calls) == 2
    assert str(calls[0].url) == "https://auto.drom.ru/toyota/camry/"
    assert (await p.get_listing(cars[0].external_id)).color == "black"
    assert await p.search(CarSearchFilters(year_from=2026)) == []
    assert await p.search(CarSearchFilters(budget_rub=1)) == []
    before = len(calls)
    assert await p.search(CarSearchFilters(countries=["DE"])) == []
    with pytest.raises(ValueError):
        await p.search(CarSearchFilters(price_max=100))
    with pytest.raises(ValueError):
        await p.get_listing_by_url(URL + "?url=https://evil.example")
    assert len(calls) == before
    with pytest.raises(ProviderUnavailable):
        await DromProvider(transport=httpx.MockTransport(reply)).get_listing("116283061")


@pytest.mark.parametrize("encoding", ["windows-1251", "utf-8"])
async def test_provider_decodes_declared_charset_for_search_and_detail(encoding):
    def reply(request):
        # ensure_ascii=False keeps Cyrillic bytes, matching Drom's actual response.
        record = vehicle(color="черный", name="Toyota Camry — продажа")
        html = (
            '<script type="application/ld+json">'
            + json.dumps(record, ensure_ascii=False)
            + "</script>"
            + (SPECS if request.url.path.endswith(".html") else SEARCH_SPECS)
        )
        return httpx.Response(
            200,
            headers={"Content-Type": f"text/html; charset={encoding}"},
            content=html.encode(encoding),
        )

    provider = DromProvider(transport=httpx.MockTransport(reply))
    cars = await provider.search(CarSearchFilters(brand="Toyota", model="Camry"))
    assert len(cars) == 1
    assert cars[0].title == "Toyota Camry — продажа"
    assert (cars[0].color, cars[0].fuel_type, cars[0].transmission) == ("black", "hybrid", "cvt")
    detail = await provider.get_listing_by_url(URL)
    assert detail.extra["attributes"]["Владельцы"] == "1"
    assert detail.description_original.startswith("Сервисная история.")


@pytest.mark.parametrize(
    "status,html,error",
    [
        (403, "", ProviderAccessRestricted),
        (429, "", ProviderAccessRestricted),
        (302, "", ProviderUnavailable),
        (503, "", ProviderUnavailable),
        (200, "<title>Проверка безопасности</title>", ProviderAccessRestricted),
        (200, "<h1>Подтвердите, что вы не робот</h1>", ProviderAccessRestricted),
        (200, "<html>layout changed</html>", ProviderUnavailable),
    ],
)
async def test_provider_stops_on_errors_without_redirects_or_retries(status, html, error):
    calls = []

    def reply(request):
        calls.append(request)
        return httpx.Response(
            status,
            headers={"Content-Type": "text/html", "Location": "https://evil.example"},
            text=html,
        )

    with pytest.raises(error):
        await DromProvider(transport=httpx.MockTransport(reply)).search(CarSearchFilters())
    assert len(calls) == 1


@pytest.mark.parametrize("kind", ["timeout", "json", "oversize", "encoding"])
async def test_provider_reports_transport_and_payload_errors(kind):
    def reply(request):
        if kind == "timeout":
            raise httpx.ReadTimeout("simulated", request=request)
        if kind == "json":
            return httpx.Response(200, json={})
        return httpx.Response(
            200,
            headers={"Content-Type": "text/html"},
            content=b"x" * 3_000_001 if kind == "oversize" else b"\xff",
        )

    with pytest.raises(ProviderUnavailable):
        await DromProvider(transport=httpx.MockTransport(reply)).search(CarSearchFilters())


async def test_registry_import_api_and_enrichment_use_drom(client, monkeypatch):
    from app.providers.registry import get_provider
    from app.services.enrichment import enrich_listing

    assert isinstance(get_provider("drom"), DromProvider)
    (car,) = parse_drom_html(ld(vehicle()) + SPECS, page_url=URL)
    fetch = AsyncMock(return_value=car)
    monkeypatch.setattr(DromProvider, "get_listing_by_url", fetch)
    response = await client.post("/api/v1/requests", json={"filters": {}})
    rid = response.json()["id"]
    imported = await client.post(f"/api/v1/requests/{rid}/import", json={"url": URL})
    assert imported.status_code == 201, imported.text
    assert imported.json()["source"] == "drom"
    cards = await client.get(f"/api/v1/requests/{rid}/listings")
    assert cards.json()["items"][0]["source_url"] == URL
    enriched = await enrich_listing(car.model_dump(mode="json"))
    assert enriched["extra"]["details_status"] == "loaded"
    assert fetch.await_count == 2


async def test_import_validates_legacy_and_unsafe_links_before_network(monkeypatch):
    from app.services.imports import resolve_listing

    (car,) = parse_drom_html(ld(vehicle()))
    fetch = AsyncMock(return_value=car)
    monkeypatch.setattr(DromProvider, "get_listing_by_url", fetch)
    await resolve_listing("https://novosibirsk.drom.ru/toyota/camry/116283061.html")
    fetch.assert_awaited_once_with(URL)
    fetch.reset_mock()
    for unsafe in (
        URL.replace("/toyota/", "/../"),
        URL + "?url=https://evil.example",
        URL.replace("auto.drom.ru", "auto.drom.ru.evil.example"),
    ):
        with pytest.raises(ValueError):
            await resolve_listing(unsafe)
    fetch.assert_not_awaited()


async def test_api_reports_drom_restriction(client, monkeypatch):
    monkeypatch.setattr(
        DromProvider,
        "get_listing_by_url",
        AsyncMock(side_effect=ProviderAccessRestricted("Drom ограничил доступ (HTTP 403)")),
    )
    request = await client.post("/api/v1/requests", json={"filters": {}})
    imported = await client.post(
        f"/api/v1/requests/{request.json()['id']}/import", json={"url": URL}
    )
    assert imported.status_code == 422
    assert "Drom" in imported.json()["detail"]


def test_drom_publication_date_comes_from_listing_metadata_not_promotion_or_description():
    footer = "<div>Объявление 116283061 от 01.10.2026</div>"
    html = ld(vehicle()) + SPECS + footer
    html += '<div data-ftid="bulletin-description">Объявление 116283061 от 26.11.2026</div>'
    (car,) = parse_drom_html(html, page_url=URL)
    assert car.published_at == datetime(2026, 10, 1, tzinfo=UTC)
    (summary,) = parse_drom_html(
        ld(vehicle())
        + SEARCH_SPECS.replace(
            "</div></div>", '</div><div data-ftid="bull_date">сегодня</div></div>'
        )
    )
    assert summary.published_at is None
    assert summary.source_updated_at is not None


@pytest.mark.parametrize("limit,expected", [(1, ["116283062"]), (20, ["116283062", "116283061"])])
async def test_drom_search_reads_publication_dates_and_orders_newest_first(limit, expected):
    other_url = URL.replace("116283061", "116283062")
    old = vehicle()
    new = vehicle(offers=vehicle()["offers"] | {"url": other_url})

    def reply(request):
        if request.url.path.endswith("116283061.html"):
            html = ld(old) + "<div>Объявление 116283061 от 01.10.2026</div>"
        elif request.url.path.endswith("116283062.html"):
            html = ld(new) + "<div>Объявление 116283062 от 25.11.2026</div>"
        else:
            html = ld(old) + ld(new)
        return httpx.Response(200, headers={"Content-Type": "text/html"}, text=html)

    cars = await DromProvider(transport=httpx.MockTransport(reply)).search(
        CarSearchFilters(limit=limit)
    )
    assert [c.external_id for c in cars] == expected
    assert all(c.published_at is not None for c in cars)


async def test_drom_publication_reads_are_bounded_and_keep_unknowns_on_detail_failure():
    records = [
        vehicle(offers=vehicle()["offers"] | {"url": URL.replace("116283061", str(116283061 + i))})
        for i in range(10)
    ]
    calls = []

    def reply(request):
        calls.append(request)
        if request.url.path.endswith(".html"):
            return httpx.Response(503)
        return httpx.Response(
            200,
            headers={"Content-Type": "text/html"},
            text="".join(ld(record) for record in records),
        )

    cars = await DromProvider(transport=httpx.MockTransport(reply)).search(CarSearchFilters())
    assert len(calls) == 9  # One search + at most eight detail pages.
    assert len(cars) == 10 and all(c.published_at is None for c in cars)


async def test_drom_security_challenge_stops_publication_reads():
    records = [
        vehicle(offers=vehicle()["offers"] | {"url": URL.replace("116283061", str(116283061 + i))})
        for i in range(10)
    ]
    detail_calls = []

    def reply(request):
        if request.url.path.endswith(".html"):
            detail_calls.append(request)
            return httpx.Response(403)
        return httpx.Response(
            200,
            headers={"Content-Type": "text/html"},
            text="".join(ld(record) for record in records),
        )

    with pytest.raises(ProviderAccessRestricted):
        await DromProvider(transport=httpx.MockTransport(reply)).search(CarSearchFilters())
    assert len(detail_calls) <= 2


async def test_honda_legend_color_survives_search_filter_and_saved_card(
    client, session, monkeypatch
):
    from app.services.listings import store_listing
    from telegram_bot.views import format_listing, format_listing_details

    url = "https://auto.drom.ru/habarovsk/honda/legend/199070138.html"
    honda = vehicle(
        name="Honda Legend",
        brand="Honda",
        model="Legend",
        vehicleModelDate="1998",
        datePublished="2026-11-29",
        offers=vehicle()["offers"] | {"url": url, "price": 650000},
        mileageFromOdometer={"unitCode": "KMT", "value": 213000},
    )
    facts = {
        "Двигатель": "бензин, 3.5 л",
        "Коробка передач": "АКПП",
        "Пробег": "213 000 км",
        "Мощность": "215 л.с.",
        "Цвет": "серебристый",
        "Привод": "передний",
        "Тип кузова": "седан",
        "Владельцы": "2",
        "Руль": "правый",
        "Поколение": "3 поколение, рестайлинг",
        "Комплектация": "3.5 Euro",
    }
    table = (
        "<table>"
        + "".join(f"<tr><th>{k}</th><td>{v}</td></tr>" for k, v in facts.items())
        + "</table>"
    )

    def respond(request):
        return httpx.Response(
            200,
            headers={"Content-Type": "text/html"},
            text=ld(honda) + (table if request.url.path.endswith(".html") else ""),
        )

    provider = DromProvider(transport=httpx.MockTransport(respond))
    (found,) = await provider.search(CarSearchFilters(color="серебристый"))
    assert found.color == "silver" and found.extra["attributes"] == facts
    assert await provider.search(CarSearchFilters(color="black")) == []

    # Previously saved search summaries should show the detail facts on first browse.
    (old,) = parse_drom_html(ld(honda))
    rid = (await client.post("/api/v1/requests", json={"filters": {}})).json()["id"]
    await store_listing(session, rid, old.model_dump(mode="json"))
    await session.commit()
    fetch = AsyncMock(return_value=found)
    monkeypatch.setattr(DromProvider, "get_listing_by_url", fetch)
    path = f"/api/v1/requests/{rid}/listings"
    for _ in range(2):
        response = await client.get(path, params={"page_size": 1, "include_details": "true"})
        (row,) = response.json()["items"]
        assert row["color"] == "silver" and row["estimate"]["total_rub"]
        for text in (format_listing(row), format_listing_details(row)):
            for line in (
                "Цвет: Серебристый",
                "Привод: передний",
                "Тип кузова: седан",
                "Владельцы: 2",
                "Руль: правый",
                "Поколение: 3 поколение, рестайлинг",
                "Комплектация: 3.5 Euro",
            ):
                assert line in text
    fetch.assert_awaited_once_with(url)


async def test_main_menu_import_parses_link_before_creating_request(client, monkeypatch):
    url = "https://auto.drom.ru/omsk/honda/accord/762171150.html"
    record = vehicle(
        brand="Honda",
        model="Accord",
        name="Honda Accord",
        offers=vehicle()["offers"] | {"url": url},
    )

    def respond(request):
        assert str(request.url) == url
        return httpx.Response(200, headers={"Content-Type": "text/html"}, text=ld(record) + SPECS)

    provider = DromProvider(transport=httpx.MockTransport(respond))
    monkeypatch.setattr("app.services.imports.DromProvider", lambda: provider)
    before = (await client.get("/api/v1/requests")).json()
    failed = await client.post("/api/v1/import", json={"url": "https://auto.drom.ru/omsk/"})
    assert failed.status_code == 422
    assert (await client.get("/api/v1/requests")).json() == before

    response = await client.post("/api/v1/import", json={"url": url})
    assert response.status_code == 201, response.text
    listing = response.json()
    assert (listing["source_url"], listing["brand"], listing["model"]) == (url, "Honda", "Accord")
    request = (await client.get(f"/api/v1/requests/{listing['request_id']}")).json()
    assert request["filters"]["brand"] == "Honda" and request["filters"]["model"] == "Accord"
    rows = (await client.get(f"/api/v1/requests/{listing['request_id']}/listings")).json()["items"]
    assert [row["id"] for row in rows] == [listing["id"]]
