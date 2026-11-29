import json

import pytest
from app.parsers.auto_ru import parse_auto_ru_html
from app.parsers.avito import parse_avito_listing
from app.parsers.drom import parse_drom_html
from app.parsers.location import parse_city
from app.parsers.mobile import parse_mobile_ad
from app.services.enrichment import merge_listing_data
from app.services.listings import store_listing

from backend.tests.test_auto_ru import DETAIL_HTML, SEARCH_HTML
from backend.tests.test_auto_ru import URL as AUTO_URL
from backend.tests.test_avito import TEXT, document
from backend.tests.test_drom import SEARCH_SPECS, SPECS, URL, ld, vehicle


@pytest.mark.parametrize(
    "value,expected",
    [
        ("Смоленск", "Смоленск"),
        ("г. Москва", "Москва"),
        ("Московская обл., Химки, ул. Ленина, 1", "Химки"),
        ("Краснодарский край, Сочи", "Сочи"),
        ("Baden-Baden", "Baden-Baden"),
        ("Санкт-Петербург", "Санкт-Петербург"),
        ("ул. Ленина, 1", None),
        ("Показать карту", None),
        (None, None),
        ("", None),
    ],
)
def test_city_extraction_does_not_return_region_or_street(value, expected):
    assert parse_city(value) == expected


def test_drom_reads_city_from_each_search_card_and_primary_detail_only():
    html = ld(vehicle()) + SEARCH_SPECS.replace(
        "</div></div>", '</div><span data-ftid="bull_location">Новосибирск</span></div>'
    )
    (car,) = parse_drom_html(html)
    assert car.city == "Новосибирск"
    other = vehicle(offers=vehicle()["offers"] | {"url": URL.replace("116283061", "116283062")})
    html = ld(vehicle()) + ld(other) + SPECS
    html += '<div data-ftid="city"><span data-ftid="value">Новосибирск</span></div>'
    primary, recommendation = parse_drom_html(html, page_url=URL)
    assert primary.city == "Новосибирск" and recommendation.city is None


def test_drom_does_not_invent_city_from_url_or_header_region():
    (car,) = parse_drom_html(ld(vehicle()) + "<header>Город: Москва</header>", page_url=URL)
    assert car.city is None


def test_avito_reads_location_block_and_ignores_description_city():
    car = parse_avito_listing(document(TEXT))
    assert car.city == "Смоленск"
    text = TEXT.replace("Расположение\nСмоленск\nПоказать карту\n", "")
    text = text.replace("Два ключа.", "Авто находится в Москве. Два ключа.")
    assert parse_avito_listing(document(text)).city is None


def test_avito_reads_city_when_region_is_on_a_separate_line():
    text = TEXT.replace("Расположение\nСмоленск", "Расположение\nСмоленская обл.\nСмоленск")
    assert parse_avito_listing(document(text)).city == "Смоленск"


def test_auto_ru_city_is_scoped_to_listing_not_search_region():
    html = DETAIL_HTML + '<header class="Header2GeoButton__title">Самара</header>'
    html += (
        '<div class="CardSellerNamePlace2__address">'
        '<span class="MetroListPlace__regionName">Сочи</span></div>'
    )
    (primary,) = parse_auto_ru_html(html)
    assert primary.city == "Сочи"
    card = '<div class="ListingItem-test">' + SEARCH_HTML
    card += '<span class="MetroListPlace__regionName">Москва</span></div>'
    (result,) = parse_auto_ru_html(card)
    assert result.source_url == AUTO_URL and result.city == "Москва"


def test_mobile_city_comes_from_explicit_seller_address():
    from pathlib import Path

    payload = json.loads((Path(__file__).parent / "fixtures/mobile_search.json").read_text())
    ad = payload["ads"][0]
    ad["seller"]["address"]["city"] = "Berlin"
    assert parse_mobile_ad(ad).city == "Berlin"


async def test_city_survives_storage_api_and_empty_detail_update(client, session):
    rid = (await client.post("/api/v1/requests", json={"filters": {}})).json()["id"]
    (car,) = parse_drom_html(
        ld(vehicle())
        + SEARCH_SPECS.replace(
            "</div></div>", '</div><span data-ftid="bull_location">Новосибирск</span></div>'
        )
    )
    data = merge_listing_data(car.model_dump(mode="json"), {"city": None})
    listing = await store_listing(session, rid, data)
    await session.commit()
    result = (await client.get(f"/api/v1/requests/{rid}/listings")).json()
    assert result["items"][0]["city"] == "Новосибирск"
    details = (await client.get(f"/api/v1/requests/{rid}/listings/{listing.id}")).json()
    assert details["city"] == "Новосибирск"
