"""Inspect mobile.de in visible system Chrome with an isolated persistent profile."""

import argparse
import asyncio
import json
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from app.domain.errors import InvalidListing
from app.domain.schemas import CarListing, CarSearchFilters
from app.domain.urls import validate_public_url
from app.parsers.mobile_de import HOSTS, parse_mobile_de_html
from app.providers.avito_probe import chrome_environment
from app.providers.base import ProviderAccessRestricted, ProviderUnavailable, matches
from app.providers.public_browser import SNAPSHOT, ensure_available, search_url

if TYPE_CHECKING:
    from playwright.async_api import BrowserContext, Page

EXPERIMENT_DIR = Path(__file__).resolve().parents[3] / "artifacts" / "mobile-de-chrome"
PROFILE_DIR = EXPERIMENT_DIR / "profile"
REPORT_PATH = EXPERIMENT_DIR / "last-search.json"
SCREENSHOT_PATH = EXPERIMENT_DIR / "last-page.png"


@asynccontextmanager
async def open_chrome() -> AsyncIterator["BrowserContext"]:
    try:
        from playwright.async_api import async_playwright
    except ImportError:
        raise ProviderUnavailable(
            "Python Playwright не установлен. Выполните uv sync --frozen."
        ) from None
    PROFILE_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    environment: dict[str, str | float | bool] = {
        key: value for key, value in chrome_environment().items()
    }
    async with async_playwright() as playwright:
        context = await playwright.chromium.launch_persistent_context(
            str(PROFILE_DIR),
            channel="chrome",
            headless=False,
            locale="de-DE",
            env=environment,
        )
        try:
            context.set_default_timeout(15000)
            yield context
        finally:
            await context.close()


async def wait_for_user() -> None:
    print(
        "\nОткрылся отдельный Chrome со страницей mobile.de.\n"
        "Посмотрите, что показывает сайт. Можно вручную принять cookies и проверить страницу.\n"
        "После Enter скрипт прочитает текущую страницу без повторной загрузки.\n"
        "Расширения и VPN основного профиля Chrome в этот профиль не переносятся.",
        flush=True,
    )
    await asyncio.to_thread(input, "Нажмите Enter, когда закончите осмотр: ")


async def wait_before_close() -> None:
    await asyncio.to_thread(
        input, "\nОкно остаётся открытым. Нажмите Enter, чтобы закрыть Chrome: "
    )


async def capture_page(page: "Page", report: dict[str, Any]) -> None:
    try:
        report["page"] = {"url": page.url, "title": await page.title()}
        SCREENSHOT_PATH.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        await page.screenshot(path=str(SCREENSHOT_PATH), full_page=False, timeout=3000)
        report["screenshot"] = str(SCREENSHOT_PATH)
    except Exception as error:
        # A closed page must not hide the original navigation/parser error.
        report["capture_error"] = str(error)


async def run_probe(
    filters: CarSearchFilters,
    *,
    pause: Callable[[], Awaitable[None]] | None = None,
    finish: Callable[[], Awaitable[None]] | None = None,
    start_url: str | None = None,
    inspect_only: bool = False,
    report: dict[str, Any] | None = None,
) -> list[CarListing]:
    report = report if report is not None else {}
    url = validate_public_url(start_url or search_url("mobile_de", filters), HOSTS)
    async with open_chrome() as context:
        page = context.pages[0] if context.pages else await context.new_page()
        cancelled = False
        captured = False
        try:
            response = await page.goto(url, wait_until="domcontentloaded", timeout=30000)
            report["initial_http_status"] = response.status if response else None
            print(
                f"Первое открытие: HTTP {report['initial_http_status']} · "
                f"{await page.title()}\n{page.url}",
                flush=True,
            )
            if pause is not None:
                await pause()
            await capture_page(page, report)
            captured = True
            if inspect_only:
                return []
            # Check the current page after manual inspection, not a stale response
            # status from before a user-initiated reload or consent interaction.
            current_url = validate_public_url(page.url, HOSTS)
            ensure_available(
                "mobile_de",
                current_url,
                await page.title() + "\n" + (await page.locator("body").inner_text())[:3000],
            )
            html = await page.evaluate(
                SNAPSHOT,
                {
                    "source": "mobile_de",
                    "detail": urlsplit(current_url).path == "/fahrzeuge/details.html",
                },
            )
            if not isinstance(html, str) or len(html.encode("utf-8")) > 3_000_000:
                raise ProviderUnavailable("mobile.de: превышен допустимый размер данных")
            cars = parse_mobile_de_html(html, page_url=current_url)
            results = [car for car in cars if matches(car, filters)][: filters.limit]
            for car in results:
                print(f"{car.title} · {car.price} {car.currency}\n{car.source_url}", flush=True)
            print(
                f"Прочитано объявлений: {len(cars)}, подошло под фильтры: {len(results)}",
                flush=True,
            )
            return results
        except (KeyboardInterrupt, asyncio.CancelledError):
            cancelled = True
            raise
        except Exception as error:
            if not captured:
                await capture_page(page, report)
            print(f"\n{type(error).__name__}: {error}", flush=True)
            raise
        finally:
            if finish is not None and not cancelled:
                await finish()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Посмотреть mobile.de в видимом Chrome (по умолчанию BMW X5)"
    )
    parser.add_argument("--no-pause", action="store_true", help="Без ожидания Enter")
    parser.add_argument(
        "--inspect-only", action="store_true", help="Только осмотр страницы, без разбора объявлений"
    )
    parser.add_argument("--url", help="Открыть конкретную публичную HTTPS-ссылку mobile.de")
    parser.add_argument("--brand")
    parser.add_argument("--model")
    parser.add_argument("--year-from", type=int)
    parser.add_argument("--max-mileage", type=int)
    parser.add_argument("--color")
    parser.add_argument("--limit", type=int, default=4)
    args = parser.parse_args()
    filters = CarSearchFilters(
        brand=args.brand or ("BMW" if not args.url else None),
        model=args.model or ("X5" if not args.url and not args.brand else None),
        countries=["DE"],
        year_from=args.year_from,
        max_mileage_km=args.max_mileage,
        color=args.color or None,
        limit=args.limit,
    )
    print(
        f"Отдельный профиль: {PROFILE_DIR}\nОтчёт: {REPORT_PATH}\nСнимок: {SCREENSHOT_PATH}",
        flush=True,
    )
    report: dict[str, Any] = {"filters": filters.model_dump(mode="json"), "items": []}
    exit_code = 0
    try:
        cars = asyncio.run(
            run_probe(
                filters,
                pause=None if args.no_pause else wait_for_user,
                finish=None if args.no_pause or args.inspect_only else wait_before_close,
                start_url=args.url,
                inspect_only=args.inspect_only,
                report=report,
            )
        )
        report.update(
            status="inspected" if args.inspect_only else "ok",
            items=[car.model_dump(mode="json") for car in cars],
        )
    except ProviderAccessRestricted as error:
        report.update(status="blocked", error=str(error))
        exit_code = 2
    except InvalidListing as error:
        report.update(status="parse_error", error=str(error))
        exit_code = 1
    except KeyboardInterrupt:
        report.update(status="cancelled")
        exit_code = 130
    except Exception as error:
        report.update(status="error", error=str(error))
        exit_code = 1
    EXPERIMENT_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    REPORT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"Статус: {report['status']}. {report.get('error', '')}", flush=True)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
