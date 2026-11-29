"""The local Chrome experiment keeps human verification and search in one profile."""

import asyncio
import json
import os
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock

import pytest
from app.domain.schemas import CarSearchFilters
from app.providers import avito_probe
from app.providers.base import ProviderAccessRestricted

from backend.tests.test_avito import URL, document


@pytest.fixture
def browser(monkeypatch):
    context = MagicMock()
    page = MagicMock()
    page.goto = AsyncMock(return_value=MagicMock(status=200))
    page.is_closed.return_value = False
    page.title = AsyncMock(return_value="Авито")
    page.locator.return_value.inner_text = AsyncMock(return_value="Автомобили")
    popup = page.get_by_text.return_value.locator.return_value
    popup.get_by_role.return_value.click = AsyncMock()
    page.evaluate = AsyncMock(return_value=[URL, URL])
    context.pages = [page]

    @asynccontextmanager
    async def open_chrome():
        yield context

    monkeypatch.setattr(avito_probe, "open_chrome", open_chrome)
    monkeypatch.setattr(avito_probe, "load_page", AsyncMock())
    monkeypatch.setattr(avito_probe, "apply_filters", AsyncMock())
    monkeypatch.setattr(avito_probe, "read_listing", AsyncMock(return_value=document()))
    return context, page


async def test_manual_verification_and_search_share_one_browser_context(browser):
    context, page = browser
    page.goto.return_value.status = 429
    page.locator.return_value.inner_text.return_value = "Доступ ограничен: проблема с IP"

    async def user_verifies():
        page.locator.return_value.inner_text.return_value = "Автомобили"

    cars = await avito_probe.run_probe(
        CarSearchFilters(brand="Toyota", model="Camry", color="black"), pause=user_verifies
    )
    assert len(cars) == 1 and cars[0].source == "avito"
    avito_probe.read_listing.assert_awaited_once_with(context, URL)


async def test_unresolved_challenge_stops_before_any_search(browser):
    _, page = browser
    page.locator.return_value.inner_text.return_value = "Страница не загрузилась из-за проблем с IP"
    with pytest.raises(ProviderAccessRestricted):
        await avito_probe.run_probe(CarSearchFilters(brand="Toyota", model="Camry"))
    avito_probe.load_page.assert_not_awaited()
    avito_probe.read_listing.assert_not_awaited()


async def test_city_is_confirmed_while_waiting_for_enter(browser):
    _, page = browser
    popup = page.get_by_text.return_value.locator.return_value
    confirmed = asyncio.Event()
    popup.get_by_role.return_value.click.side_effect = lambda **kwargs: confirmed.set()

    async def pause():
        await asyncio.wait_for(confirmed.wait(), timeout=1)

    await avito_probe.handle_entry_prompts(page, pause)
    page.get_by_text.assert_called_once_with("Это ваш город?", exact=True)
    popup.get_by_role.assert_called_once_with("button", name="Да", exact=True)


def test_closed_manual_window_is_reported_as_cancelled(browser, monkeypatch, tmp_path):
    _, page = browser

    async def close_window():
        page.is_closed.return_value = True
        page.title.side_effect = RuntimeError("Target page has been closed")

    monkeypatch.setattr(avito_probe, "wait_for_user", close_window)
    monkeypatch.setattr(avito_probe, "EXPERIMENT_DIR", tmp_path)
    monkeypatch.setattr(avito_probe, "REPORT_PATH", tmp_path / "report.json")
    monkeypatch.setattr("sys.argv", ["avito_probe"])
    code = avito_probe.main()
    assert code == 130
    assert json.loads(avito_probe.REPORT_PATH.read_text())["status"] == "cancelled"
    avito_probe.load_page.assert_not_awaited()


async def test_parsed_results_must_match_filters_even_in_manual_browser(browser):
    cars = await avito_probe.run_probe(
        CarSearchFilters(brand="Toyota", model="Camry", year_from=2021)
    )
    assert cars == []


def test_startup_error_preserves_browser_failure_after_long_launch_command(
    monkeypatch, tmp_path, capsys
):
    error = "<launching> " + "--chrome-option " * 100 + "\n[err] Chrome startup failure"

    async def failed_probe(*args, **kwargs):
        raise RuntimeError(error)

    report_path = tmp_path / "last-search.json"
    monkeypatch.setattr(avito_probe, "run_probe", failed_probe)
    monkeypatch.setattr(avito_probe, "EXPERIMENT_DIR", tmp_path)
    monkeypatch.setattr(avito_probe, "REPORT_PATH", report_path)
    monkeypatch.setattr("sys.argv", ["avito_probe", "--no-pause"])

    assert avito_probe.main() == 1
    assert json.loads(report_path.read_text())["error"] == error
    assert "[err] Chrome startup failure" in capsys.readouterr().out


@pytest.mark.parametrize("snap", [True, False])
async def test_system_chrome_uses_compatible_desktop_environment(monkeypatch, tmp_path, snap):
    import playwright.async_api

    prefix = "/snap/code/281" if snap else "/opt/custom-gtk"
    schema_dir = f"{prefix}/share/glib-2.0/schemas"
    gtk_path = f"{prefix}/lib/gtk-3.0"
    monkeypatch.setenv("GSETTINGS_SCHEMA_DIR", schema_dir)
    monkeypatch.setenv("GTK_PATH", gtk_path)
    monkeypatch.setenv("XDG_DATA_DIRS", f"/home/user/snap/code/281:{prefix}/share:/usr/share")
    monkeypatch.setenv("DISPLAY", ":1")
    context = MagicMock()
    context.grant_permissions = AsyncMock()
    context.close = AsyncMock()
    chromium = MagicMock()
    chromium.launch_persistent_context = AsyncMock(return_value=context)
    manager = MagicMock()
    manager.__aenter__ = AsyncMock(return_value=MagicMock(chromium=chromium))
    monkeypatch.setattr(playwright.async_api, "async_playwright", lambda: manager)
    monkeypatch.setattr(avito_probe, "PROFILE_DIR", tmp_path / "profile")

    async with avito_probe.open_chrome():
        assert [call.kwargs["origin"] for call in context.grant_permissions.await_args_list] == [
            "https://www.avito.ru",
            "https://avito.ru",
        ]
        assert all(
            call.args == (["geolocation"],) for call in context.grant_permissions.await_args_list
        )
        env = chromium.launch_persistent_context.call_args.kwargs["env"]
        assert env["DISPLAY"] == ":1"
        assert "/usr/share" in env["XDG_DATA_DIRS"].split(":")
        assert "/home/user/snap/code/281" not in env["XDG_DATA_DIRS"].split(":")
        if snap:
            assert "GSETTINGS_SCHEMA_DIR" not in env
            assert "GTK_PATH" not in env
        else:
            assert env["GSETTINGS_SCHEMA_DIR"] == schema_dir
            assert env["GTK_PATH"] == gtk_path
        assert os.environ["GSETTINGS_SCHEMA_DIR"] == schema_dir

    context.close.assert_awaited_once()
