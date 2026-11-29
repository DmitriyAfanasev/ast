import asyncio
import json
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock
from urllib.parse import parse_qs, urlsplit

import pytest
from app.domain.schemas import CarSearchFilters
from app.providers import public_browser
from app.providers.base import ProviderAccessRestricted, ProviderUnavailable

from backend.tests.test_new_marketplaces import ENCAR_CARD, ENCAR_URL


@pytest.mark.parametrize(
    "source,url,expected",
    [
        ("encar", "https://car.encar.com/list/car", True),
        ("encar", "https://ci.encar.com/js/public.js", True),
        ("mobile_de", "https://suchen.mobile.de/auto/bmw-x5.html", True),
        ("mobile_de", "https://img.classistatic.de/photo.jpg", True),
        ("encar", "https://car.encar.com.evil.example/", False),
        ("encar", "https://127.0.0.1/", False),
        ("mobile_de", "http://suchen.mobile.de/", False),
        ("mobile_de", "https://user:secret@suchen.mobile.de/", False),
        ("mobile_de", "https://suchen.mobile.de:8443/", False),
    ],
)
def test_browser_only_allows_public_marketplace_and_cdn_requests(source, url, expected):
    assert public_browser.allowed_browser_request(url, source) == expected


@pytest.mark.parametrize(
    "source,url,status,title",
    [
        ("mobile_de", "https://suchen.mobile.de/auto/bmw-x5.html", 403, "Access denied"),
        ("encar", "https://fem.encar.com/client-verification/blocked", 200, "Encar"),
        ("encar", "https://car.encar.com/list/car", 429, "Encar"),
    ],
)
async def test_challenge_stops_loading_before_extracting_any_listings(source, url, status, title):
    page = AsyncMock()
    page.url = url
    page.goto.return_value.status = status
    page.title.return_value = title
    page.locator = MagicMock(return_value=AsyncMock(inner_text=AsyncMock(return_value=title)))
    with pytest.raises(ProviderAccessRestricted):
        await public_browser.load_page(page, source, url, detail=False)
    page.evaluate.assert_not_awaited()
    page.wait_for_function.assert_not_awaited()
    assert page.goto.await_count == 1


@pytest.mark.parametrize("status", [200, 403])
@pytest.mark.parametrize(
    "body,reason",
    [
        (
            "Unfortunately, we have to inform you that access to the mobile.de website "
            "is not available from your current location.",
            "местоположения",
        ),
        (
            "Zugriff verweigert\nError Reference: 0.573ad417.1795709589.dde6973\n"
            "Aus Sicherheitsgründen mussten wir den Zugriff auf unsere Daten leider verweigern.",
            "проверку",
        ),
    ],
)
async def test_mobile_access_denials_show_reason_without_waiting_for_listings(status, body, reason):
    page = AsyncMock()
    page.url = "https://suchen.mobile.de/auto/bmw-x5.html"
    page.goto.return_value.status = status
    page.title.return_value = "mobile.de"
    page.locator = MagicMock(return_value=AsyncMock(inner_text=AsyncMock(return_value=body)))
    with pytest.raises(ProviderAccessRestricted, match=reason):
        await public_browser.load_page(page, "mobile_de", page.url, detail=False)
    page.wait_for_function.assert_not_awaited()
    page.evaluate.assert_not_awaited()


def test_public_search_urls_use_known_filters_without_api_credentials():
    url = public_browser.search_url("encar", CarSearchFilters(brand="BMW", model="X5"))
    payload = json.loads(parse_qs(urlsplit(url).query)["search"][0])
    assert "Manufacturer.BMW." in payload["action"] and "ModelGroup.X5." in payload["action"]
    assert urlsplit(url).hostname == "car.encar.com"
    assert public_browser.search_url("mobile_de", CarSearchFilters(brand="BMW", model="X5")) == (
        "https://suchen.mobile.de/auto/bmw-x5.html"
    )


def mock_context(monkeypatch):
    context = AsyncMock()
    page = context.new_page.return_value
    page.url = "https://car.encar.com/list/car"

    @asynccontextmanager
    async def open_browser(source):
        yield context

    monkeypatch.setattr(public_browser, "open_browser", open_browser)
    html = "".join(ENCAR_CARD.replace("42271940", str(42271940 + i)) for i in range(12))
    monkeypatch.setattr(public_browser, "load_page", AsyncMock(return_value=html))
    return context


async def test_search_reads_at_most_eight_details_with_concurrency_two(monkeypatch):
    mock_context(monkeypatch)
    browser = public_browser.PlaywrightMarketplaceBrowser("encar")
    current = maximum = calls = 0

    async def read(context, url, seed=None):
        nonlocal current, maximum, calls
        calls += 1
        current += 1
        maximum = max(maximum, current)
        try:
            await asyncio.sleep(0.01)
            raise ProviderUnavailable("temporary detail failure")
        finally:
            current -= 1

    monkeypatch.setattr(browser, "_read", read)
    cars = await browser.search(CarSearchFilters(brand="BMW", model="X5"))
    assert len(cars) == 12 and calls == 8 and maximum == 2


async def test_challenge_during_details_stops_queued_reads(monkeypatch):
    mock_context(monkeypatch)
    browser = public_browser.PlaywrightMarketplaceBrowser("encar")
    read = AsyncMock(side_effect=ProviderAccessRestricted("HTTP 403"))
    monkeypatch.setattr(browser, "_read", read)
    with pytest.raises(ProviderAccessRestricted):
        await browser.search(CarSearchFilters())
    assert read.await_count <= 2


async def test_read_rejects_changed_markup_without_losing_search_summary(monkeypatch):
    context = AsyncMock()
    page = context.new_page.return_value
    page.url = ENCAR_URL
    monkeypatch.setattr(
        public_browser, "load_page", AsyncMock(return_value="<p>layout changed</p>")
    )
    browser = public_browser.PlaywrightMarketplaceBrowser("encar")
    with pytest.raises(ProviderUnavailable):
        await browser._read(context, ENCAR_URL)
    page.close.assert_awaited_once()


async def test_encar_uses_korean_language_and_seoul_timezone(monkeypatch):
    import playwright.async_api

    browser = AsyncMock()
    runtime = AsyncMock()
    runtime.__aenter__.return_value.chromium.launch.return_value = browser
    monkeypatch.setattr(playwright.async_api, "async_playwright", lambda: runtime)
    async with public_browser.open_browser("encar"):
        options = browser.new_context.await_args.kwargs
        assert options["locale"] == "ko-KR"
        assert options["extra_http_headers"]["Accept-Language"] == "ko"
        assert options["timezone_id"] == "Asia/Seoul"
