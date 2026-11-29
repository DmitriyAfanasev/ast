import json
from datetime import UTC, datetime
from unittest.mock import AsyncMock

import pytest
from app.domain.schemas import CarSearchFilters
from app.parsers.encar import parse_encar_html
from app.parsers.encar import validate_listing_url as encar_url
from app.parsers.mobile_de import parse_mobile_de_html
from app.parsers.mobile_de import validate_listing_url as mobile_url
from app.providers.base import ProviderAccessRestricted
from app.providers.encar import EncarProvider
from app.providers.mobile_de import MobileDeProvider

ENCAR_URL = "https://fem.encar.com/cars/detail/42271940"
MOBILE_URL = "https://suchen.mobile.de/fahrzeuge/details.html?id=123456789"

# Synthetic fragments following the public Encar DOM inspected 2026-11-26.
ENCAR_CARD = f'''<a href="{ENCAR_URL}?type=detail" class="ItemBigImage_link_item__example">
<strong class="ItemBigImage_name__example">BMW X5 (G05) M50d</strong>
<ul class="ItemBigImage_info__example"><li>19/02식</li><li>79,042km</li>
<li>디젤</li><li>서울</li></ul>
<span data-intl-currency="true"><span data-intl-currency-amount="53800000">5,380</span>만원</span>
<img src="https://ci.encar.com/carpicture/example.jpg">
</a>'''
ENCAR_DETAIL = """<h3><span>X5 (G05)</span><span>M50d</span></h3>
<dl><dt>연식</dt><dd>19/02식</dd><dt>주행거리</dt><dd>79,042km</dd><dt>연료</dt><dd>디젤</dd></dl>
<ul><li><strong>배기량</strong><span>2,993cc</span></li>
<li><strong>변속기</strong><span>오토</span></li>
<li><strong>색상</strong><span>검정색</span></li>
<li><strong>지역</strong><span>서울</span></li></ul>
<p data-intl-currency="true"><span data-intl-currency-amount="53800000">5,380</span>만원</p>"""


def mobile_html(**changes):
    # Schema.org fixture, not an observed response from the currently blocked website.
    node = {
        "@type": "Car",
        "name": "BMW X5 xDrive30d",
        "brand": {"name": "BMW"},
        "model": "X5",
        "vehicleModelDate": "2022",
        "offers": {
            "url": MOBILE_URL,
            "price": "43990.50",
            "priceCurrency": "EUR",
            "availableAtOrFrom": {"address": {"addressLocality": "Berlin"}},
        },
        "mileageFromOdometer": {"value": 42000, "unitCode": "KMT"},
        "vehicleEngine": {
            "engineDisplacement": {"value": 2993, "unitText": "cm3"},
            "enginePower": {"value": 183, "unitText": "kW"},
        },
        "fuelType": "Diesel",
        "vehicleTransmission": "Automatik",
        "color": "Schwarz",
        "datePublished": "2026-11-20T12:00:00Z",
        "image": ["https://img.classistatic.de/api/v1/mo-prod/images/example"],
        "description": "Service history. test@example.org +49 123 45678901",
    }
    node.update(changes)
    return '<script type="application/ld+json">' + json.dumps(node) + "</script>"


def test_encar_search_normalizes_won_registration_and_city():
    (car,) = parse_encar_html(ENCAR_CARD)
    assert (car.source, car.external_id, car.brand, car.model) == ("encar", "42271940", "BMW", "X5")
    assert (car.price, car.currency, car.country, car.city) == (53800000, "KRW", "KR", "Seoul")
    assert (car.year, car.mileage_km, car.fuel_type) == (2019, 79042, "diesel")
    assert car.published_at is None  # Registration is not the publication date.
    assert car.engine_volume_cm3 is None and car.power_hp is None
    assert len(car.photos) == 1 and not car.demonstration


def test_encar_detail_adds_visible_exact_displacement_without_seller_contacts():
    (car,) = parse_encar_html(ENCAR_DETAIL, page_url=ENCAR_URL)
    assert (car.brand, car.model, car.engine_volume_cm3, car.transmission, car.color) == (
        "BMW",
        "X5",
        2993,
        "automatic",
        "black",
    )
    assert car.city == "Seoul" and car.power_hp is None
    assert car.provenance["verification"] == "seller_claims_unverified"


def test_encar_korean_brand_and_model_variants_match_common_search_names():
    (car,) = parse_encar_html(
        ENCAR_CARD.replace("BMW X5 (G05) M50d", "현대 더 뉴 그랜저 IG 2.5 르블랑")
    )
    assert (car.brand, car.model) == ("Hyundai", "Grandeur")
    detail = ENCAR_DETAIL.replace("X5 (G05)", "더 뉴 그랜저 IG").replace("M50d", "2.5 르블랑")
    (car,) = parse_encar_html(detail, page_url=ENCAR_URL)
    assert (car.brand, car.model) == ("Hyundai", "Grandeur")


def test_encar_province_is_not_invented_city_and_lease_is_not_cash_price():
    (car,) = parse_encar_html(ENCAR_CARD.replace("서울", "경기"))
    assert car.city is None and car.extra["region"] == "경기"
    assert parse_encar_html(ENCAR_CARD.replace("5,380</span>", "5,380</span>리스")) == []


def test_mobile_public_schema_normalizes_facts_city_photos_and_publication():
    (car,) = parse_mobile_de_html(mobile_html())
    assert (car.source, car.external_id, car.brand, car.model) == (
        "mobile_de",
        "123456789",
        "BMW",
        "X5",
    )
    assert str(car.price) == "43990.50" and car.currency == "EUR"
    assert (car.city, car.year, car.mileage_km, car.engine_volume_cm3) == (
        "Berlin",
        2022,
        42000,
        2993,
    )
    assert (car.fuel_type, car.transmission, car.color) == ("diesel", "automatic", "black")
    assert car.power_kw == 183 and str(car.power_hp) == "248.81"
    assert car.published_at == datetime(2026, 11, 20, 12, tzinfo=UTC)
    assert "test@example.org" not in str(car.model_dump())
    assert "123 45678901" not in car.description_original
    assert len(car.photos) == 1 and not car.demonstration


def test_mobile_detail_german_labels_and_no_invented_engine_displacement():
    html = (
        mobile_html(vehicleEngine={})
        + """<dl>
    <dt>Hubraum</dt><dd>2.993 cm³</dd><dt>Leistung</dt><dd>183 kW (249 PS)</dd>
    <dt>Inserat online seit</dt><dd>20.11.2026</dd></dl>"""
    )
    (car,) = parse_mobile_de_html(html, page_url=MOBILE_URL)
    assert car.engine_volume_cm3 == 2993 and car.power_kw == 183
    (car,) = parse_mobile_de_html(mobile_html(vehicleEngine={}))
    assert car.engine_volume_cm3 is None


@pytest.mark.parametrize(
    "parser,url", [(parse_encar_html, ENCAR_URL), (parse_mobile_de_html, MOBILE_URL)]
)
def test_unknown_markup_and_private_application_state_are_not_listings(parser, url):
    for html in (
        "<html>layout changed</html>",
        '<script id="__NEXT_DATA__">{"price":100,"brand":"BMW"}</script>',
    ):
        with pytest.raises(ValueError):
            parser(html, page_url=url)


@pytest.mark.parametrize("validate,url", [(encar_url, ENCAR_URL), (mobile_url, MOBILE_URL)])
@pytest.mark.parametrize("mutation", ["http", "host", "credentials", "port", "redirect"])
def test_marketplace_urls_reject_unsafe_input(validate, url, mutation):
    bad = {
        "http": url.replace("https:", "http:"),
        "host": url.replace(".com/", ".com.evil.example/").replace(".de/", ".de.evil.example/"),
        "credentials": url.replace("https://", "https://user:secret@"),
        "port": url.replace(".com/", ".com:8443/").replace(".de/", ".de:8443/"),
        "redirect": url + ("&" if "?" in url else "?") + "url=https://evil.example",
    }[mutation]
    with pytest.raises(ValueError):
        validate(bad)


def test_legacy_encar_and_mobile_tracking_links_are_canonicalized():
    assert encar_url("https://www.encar.com/dc/dc_cardetailview.do?carid=42271940") == ENCAR_URL
    assert mobile_url(MOBILE_URL + "&ref=srp&utm_source=share") == MOBILE_URL
    with pytest.raises(ValueError):
        mobile_url(MOBILE_URL + "&id=987654321")


@pytest.mark.parametrize(
    "provider_cls,parser,html,country",
    [
        (EncarProvider, parse_encar_html, ENCAR_CARD, "KR"),
        (MobileDeProvider, parse_mobile_de_html, mobile_html(), "DE"),
    ],
)
async def test_public_providers_filter_sort_and_import_without_api(
    provider_cls, parser, html, country
):
    (listing,) = parser(html)
    browser = AsyncMock()
    browser.search.return_value = [listing]
    browser.get_listing.return_value = listing
    provider = provider_cls(browser=browser)
    cars = await provider.search(CarSearchFilters(brand="BMW", model="X5", countries=[country]))
    assert cars == [listing]
    assert await provider.search(CarSearchFilters(countries=["RU"])) == []
    assert (
        await provider.get_listing_by_url(listing.source_url)
    ).external_id == listing.external_id
    assert browser.search.await_count == 1


async def test_registry_aliases_and_api_import_store_public_sources(client, monkeypatch):
    from app.providers.registry import get_provider

    assert isinstance(get_provider("encor"), EncarProvider)
    assert isinstance(get_provider("mobile_de"), MobileDeProvider)
    for cls, parser, html, url, source in (
        (EncarProvider, parse_encar_html, ENCAR_CARD, ENCAR_URL, "encar"),
        (MobileDeProvider, parse_mobile_de_html, mobile_html(), MOBILE_URL, "mobile_de"),
    ):
        (car,) = parser(html)
        monkeypatch.setattr(cls, "get_listing_by_url", AsyncMock(return_value=car))
        rid = (await client.post("/api/v1/requests", json={"filters": {}})).json()["id"]
        imported = await client.post(f"/api/v1/requests/{rid}/import", json={"url": url})
        assert imported.status_code == 201, imported.text
        assert imported.json()["source"] == source
        assert (await client.get(f"/api/v1/requests/{rid}/listings")).json()["items"][0]["city"]


async def test_mobile_link_import_uses_public_pages_when_credentials_are_missing(
    client, api_application, monkeypatch
):
    from app.providers.mobile import MobileProvider

    (car,) = parse_mobile_de_html(mobile_html())
    monkeypatch.setattr(api_application.state.settings, "mobile_enabled", True)
    monkeypatch.setattr(api_application.state.settings, "mobile_api_password", "")
    public = AsyncMock(return_value=car)
    api = AsyncMock(side_effect=AssertionError("Public import attempted Search API"))
    monkeypatch.setattr(MobileDeProvider, "get_listing_by_url", public)
    monkeypatch.setattr(MobileProvider, "get_listing", api)
    rid = (await client.post("/api/v1/requests", json={"filters": {}})).json()["id"]
    response = await client.post(f"/api/v1/requests/{rid}/import", json={"url": MOBILE_URL})
    assert response.status_code == 201, response.text
    assert response.json()["source"] == "mobile_de"
    public.assert_awaited_once_with(MOBILE_URL)
    api.assert_not_awaited()


@pytest.mark.parametrize("provider_cls", [EncarProvider, MobileDeProvider])
async def test_public_restrictions_are_errors_without_fake_fallback(provider_cls):
    browser = AsyncMock()
    browser.search.side_effect = ProviderAccessRestricted("HTTP 403")
    with pytest.raises(ProviderAccessRestricted):
        await provider_cls(browser=browser).search(CarSearchFilters())


async def test_mobile_de_uses_configured_search_api_for_search_and_detail(monkeypatch):
    from app.core.config import Settings
    from app.providers.mobile import MobileProvider
    from app.providers.registry import get_provider
    from app.services.imports import resolve_listing

    (car,) = parse_mobile_de_html(mobile_html())
    api_car = car.model_copy(
        update={"source": "mobile", "provenance": {"method": "authorized_api"}}
    )
    from app.providers.public_browser import PlaywrightMarketplaceBrowser

    monkeypatch.setattr(PlaywrightMarketplaceBrowser, "search", AsyncMock(return_value=[]))
    search = AsyncMock(return_value=[api_car])
    detail = AsyncMock(return_value=api_car)
    monkeypatch.setattr(MobileProvider, "search", search)
    monkeypatch.setattr(MobileProvider, "get_listing", detail)
    credentials = dict(mobile_api_username="user", mobile_api_password="password")
    provider = get_provider("mobile_de", mobile_enabled=True, **credentials)
    filters = CarSearchFilters(countries=["DE", "KR"])
    listings = await provider.search(filters)
    assert [listing.source for listing in listings] == ["mobile_de"]
    assert search.await_args.args[0].countries == ["DE"]
    settings = Settings(_env_file=None, MOBILE_API_ENABLED=True, llm_api_key="", **credentials)
    listing = await resolve_listing(MOBILE_URL, settings)
    assert listing.source == "mobile_de" and listing.provenance["method"] == "authorized_api"
    detail.assert_awaited_once_with("123456789")
