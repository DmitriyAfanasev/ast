import json
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock

import pytest
from app.domain.schemas import CarSearchFilters
from app.providers import mobile_de_probe
from app.providers.base import ProviderAccessRestricted

from backend.tests.test_new_marketplaces import mobile_html


@pytest.fixture
def browser(monkeypatch, tmp_path):
    context = MagicMock()
    page = MagicMock()
    page.url = "https://suchen.mobile.de/auto/bmw-x5.html"
    page.goto = AsyncMock(return_value=MagicMock(status=200))
    page.title = AsyncMock(return_value="BMW X5 | mobile.de")
    page.locator.return_value.inner_text = AsyncMock(return_value="BMW X5 43.990,50 €")
    page.evaluate = AsyncMock(return_value=mobile_html())
    page.screenshot = AsyncMock()
    context.pages = [page]
    phases = []

    @asynccontextmanager
    async def open_chrome():
        try:
            yield context
        finally:
            phases.append("closed")

    monkeypatch.setattr(mobile_de_probe, "open_chrome", open_chrome)
    monkeypatch.setattr(mobile_de_probe, "SCREENSHOT_PATH", tmp_path / "last-page.png")
    return context, page, phases


async def test_inspection_and_parsing_share_same_page_without_reload(browser):
    _, page, phases = browser
    page.goto.return_value.status = 403
    page.title.return_value = "Access denied"
    page.locator.return_value.inner_text.return_value = "Access denied"

    async def inspect():
        phases.append("inspected")
        page.title.return_value = "BMW X5"
        page.locator.return_value.inner_text.return_value = "BMW X5 43.990,50 €"

    async def finish():
        phases.append("finished")

    report = {}
    cars = await mobile_de_probe.run_probe(
        CarSearchFilters(brand="BMW", model="X5"), pause=inspect, finish=finish, report=report
    )
    assert len(cars) == 1 and cars[0].source == "mobile_de"
    assert page.goto.await_count == 1
    assert report["initial_http_status"] == 403
    assert report["page"]["title"] == "BMW X5"
    page.screenshot.assert_awaited_once()
    assert phases == ["inspected", "finished", "closed"]


async def test_blocked_page_is_kept_open_for_inspection_before_closing(browser):
    _, page, phases = browser
    page.locator.return_value.inner_text.return_value = "Access denied"

    async def finish():
        phases.append("finished")

    with pytest.raises(ProviderAccessRestricted):
        await mobile_de_probe.run_probe(CarSearchFilters(), finish=finish)
    page.evaluate.assert_not_awaited()
    assert phases == ["finished", "closed"]


async def test_inspect_only_does_not_require_supported_listing_markup(browser):
    _, page, _ = browser
    page.locator.return_value.inner_text.return_value = "Access denied"
    assert await mobile_de_probe.run_probe(CarSearchFilters(), inspect_only=True) == []
    page.evaluate.assert_not_awaited()


async def test_results_obey_filters_in_diagnostic_browser(browser):
    assert await mobile_de_probe.run_probe(CarSearchFilters(year_from=2025)) == []


def test_launch_error_preserves_full_diagnostics_in_report(monkeypatch, tmp_path, capsys):
    error = "<launching> " + "--chrome-option " * 100 + "\nChrome startup failed"
    monkeypatch.setattr(mobile_de_probe, "run_probe", AsyncMock(side_effect=RuntimeError(error)))
    monkeypatch.setattr(mobile_de_probe, "EXPERIMENT_DIR", tmp_path)
    monkeypatch.setattr(mobile_de_probe, "REPORT_PATH", tmp_path / "last-search.json")
    monkeypatch.setattr("sys.argv", ["mobile_de_prob", "--no-pause"])
    assert mobile_de_probe.main() == 1
    report = json.loads((tmp_path / "last-search.json").read_text())
    assert report["error"] == error and report["status"] == "error"
    assert "Chrome startup failed" in capsys.readouterr().out


async def test_visible_chrome_uses_separate_persistent_profile_and_default_user_agent(
    monkeypatch, tmp_path
):
    import playwright.async_api

    context = MagicMock(close=AsyncMock())
    chromium = MagicMock(launch_persistent_context=AsyncMock(return_value=context))
    manager = MagicMock()
    manager.__aenter__ = AsyncMock(return_value=MagicMock(chromium=chromium))
    monkeypatch.setattr(playwright.async_api, "async_playwright", lambda: manager)
    profile = tmp_path / "mobile-profile"
    monkeypatch.setattr(mobile_de_probe, "PROFILE_DIR", profile)
    async with mobile_de_probe.open_chrome():
        call = chromium.launch_persistent_context.call_args
        assert call.args == (str(profile),)
        assert call.kwargs["channel"] == "chrome" and call.kwargs["headless"] is False
        assert "user_agent" not in call.kwargs
        context.route.assert_not_called()
    context.close.assert_awaited_once()
