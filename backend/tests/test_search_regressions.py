from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from app.domain.schemas import CarSearchFilters
from app.providers import public_browser
from app.providers.base import ProviderUnavailable
from app.providers.drom import DromProvider
from playwright.async_api import Error as BrowserError
from playwright.async_api import TimeoutError as BrowserTimeoutError

from backend.tests.test_new_marketplaces import ENCAR_CARD, ENCAR_DETAIL, ENCAR_URL


@pytest.mark.parametrize(
    "payload,brand,model",
    [
        ({"brand": "BMW X5"}, "BMW", "X5"),
        ({"make": "  бмв   x5  "}, "BMW", "X5"),
        ({"brand": "BMW X5", "model": "x5"}, "BMW", "X5"),
        ({"brand": "Land Rover Range Rover"}, "Land Rover", "Range Rover"),
        ({"brand": "Land Rover"}, "Land Rover", None),
    ],
)
def test_combined_brand_and_model_are_normalized_before_provider_selection(payload, brand, model):
    filters = CarSearchFilters.model_validate(payload)
    assert (filters.brand, filters.model) == (brand, model)


def test_conflicting_combined_identity_is_rejected_instead_of_silently_searching_wrong_car():
    with pytest.raises(ValueError):
        CarSearchFilters(brand="BMW X5", model="M3")


def test_lexus_series_filter_matches_ct200h_listings():
    from app.parsers.drom import parse_drom_html
    from app.providers.base import matches

    from backend.tests.test_drom import URL, ld, vehicle

    (car,) = parse_drom_html(
        ld(
            vehicle(
                brand="Lexus",
                model="CT200h",
                offers={
                    "url": URL.replace("/toyota/camry/", "/lexus/ct200h/"),
                    "price": 1500000,
                    "priceCurrency": "RUB",
                },
            )
        )
    )
    assert car.model == "CT"
    assert matches(car, CarSearchFilters(brand="Lexus", model="CT"))


@pytest.mark.parametrize(
    "brand,model,path",
    [
        ("BMW X5", None, "/bmw/x5/"),
        ("Lexus", "CT", "/lexus/ct200h/"),
        ("Lexus", "CT200h", "/lexus/ct200h/"),
        ("BMW", "M3", "/bmw/m3/"),
    ],
)
async def test_drom_regression_search_paths(brand, model, path):
    calls = []

    def reply(request):
        calls.append(request.url.path)
        return httpx.Response(
            200,
            headers={"Content-Type": "text/html"},
            text=(
                '<script type="application/ld+json">{"@type":"AggregateOffer","offers":[]}</script>'
            ),
        )

    await DromProvider(transport=httpx.MockTransport(reply)).search(
        CarSearchFilters(brand=brand, model=model)
    )
    assert calls == [path]


async def test_unknown_drom_model_404_falls_back_once_to_brand_page():
    calls = []

    def reply(request):
        calls.append(request.url.path)
        if request.url.path == "/bmw/unknown-model/":
            return httpx.Response(404)
        return httpx.Response(
            200,
            headers={"Content-Type": "text/html"},
            text=(
                '<script type="application/ld+json">{"@type":"AggregateOffer","offers":[]}</script>'
            ),
        )

    assert (
        await DromProvider(transport=httpx.MockTransport(reply)).search(
            CarSearchFilters(brand="BMW", model="unknown-model")
        )
        == []
    )
    assert calls == ["/bmw/unknown-model/", "/bmw/"]


def test_rejected_http_request_is_not_automatically_retried(monkeypatch):
    from app.providers.base import ProviderRequestRejected
    from app.tasks import search

    monkeypatch.setattr(
        search,
        "run_source",
        AsyncMock(
            side_effect=ProviderRequestRejected("Drom отклонил запрос (HTTP 404)", status_code=404)
        ),
    )
    retry = Mock(side_effect=AssertionError("Permanent HTTP error must not be retried"))
    monkeypatch.setattr(search.search_source, "retry", retry)
    with pytest.raises(ProviderRequestRejected):
        search.search_source.run("test-source-task")
    retry.assert_not_called()


def test_provider_rejection_survives_worker_exception_serialization():
    import pickle

    from app.providers.base import ProviderRequestRejected

    error = ProviderRequestRejected("Drom HTTP 404", status_code=404)
    restored = pickle.loads(pickle.dumps(error))
    assert str(restored) == str(error) and restored.status_code == 404


async def test_encar_search_keeps_summaries_when_detail_navigation_times_out(monkeypatch):
    from backend.tests.test_public_browser import mock_context

    mock_context(monkeypatch)
    search_html = public_browser.load_page.return_value

    async def load(page, source, url, *, detail):
        if detail:
            raise BrowserTimeoutError("navigation timeout")
        return search_html

    monkeypatch.setattr(public_browser, "load_page", load)
    cars = await public_browser.PlaywrightMarketplaceBrowser("encar").search(CarSearchFilters())
    assert len(cars) == 12
    assert all(car.brand == "BMW" and car.model == "X5" and car.city == "Seoul" for car in cars)


def modal_page():
    page = AsyncMock()
    page.url = ENCAR_URL
    page.goto.return_value.status = 200
    page.title.return_value = "BMW X5 Encar"
    page.locator = Mock(return_value=Mock(inner_text=AsyncMock(return_value="BMW X5")))
    button = Mock()
    button.count = AsyncMock(return_value=1)
    button.first.click = AsyncMock()
    page.get_by_role = Mock(return_value=button)
    label = Mock(wait_for=AsyncMock(side_effect=BrowserTimeoutError("panel did not open")))
    page.get_by_text = Mock(return_value=label)
    page.wait_for_function.side_effect = [None, BrowserTimeoutError("panel did not open")]
    page.evaluate.return_value = ENCAR_DETAIL
    return page


async def test_encar_optional_panel_timeout_still_returns_available_vehicle_facts():
    page = modal_page()
    html = await public_browser.load_page(page, "encar", ENCAR_URL, detail=True)
    assert "data-intl-currency-amount" in html
    assert "data-details-unavailable" in html
    page.evaluate.assert_awaited_once()


@pytest.mark.parametrize(
    "error", [BrowserTimeoutError("navigation timed out"), BrowserError("connection reset")]
)
async def test_browser_detail_errors_become_source_errors_and_close_page(monkeypatch, error):
    context = AsyncMock()
    page = context.new_page.return_value
    page.url = ENCAR_URL
    monkeypatch.setattr(public_browser, "load_page", AsyncMock(side_effect=error))
    browser = public_browser.PlaywrightMarketplaceBrowser("encar")
    with pytest.raises(ProviderUnavailable):
        await browser._read(context, ENCAR_URL)
    page.close.assert_awaited_once()


def test_partial_encar_detail_preserves_known_city_and_marks_unavailable_optional_facts():
    from app.parsers.encar import parse_encar_html

    (car,) = parse_encar_html(ENCAR_CARD)
    basic = (
        ENCAR_DETAIL[: ENCAR_DETAIL.index("<ul>")]
        + ENCAR_DETAIL[ENCAR_DETAIL.index("<p data-intl-currency=") :]
    )
    basic += '<span data-details-unavailable="true"></span>'
    (enriched,) = parse_encar_html(basic, page_url=ENCAR_URL, seed=car)
    assert (enriched.city, enriched.mileage_km, enriched.fuel_type) == ("Seoul", 79042, "diesel")
    assert enriched.engine_volume_cm3 is None
    assert enriched.extra["details_status"] == "partial"
