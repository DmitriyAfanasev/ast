"""Bounded public-page reading with normal Playwright Chromium and no UA override."""

import asyncio
import json
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING
from urllib.parse import urlencode, urlsplit

from app.domain.schemas import CarListing, CarSearchFilters
from app.domain.urls import validate_public_url
from app.parsers.encar import BRANDS, parse_encar_html
from app.parsers.mobile_de import parse_mobile_de_html
from app.providers.base import ProviderAccessRestricted, ProviderUnavailable, matches

if TYPE_CHECKING:
    from playwright.async_api import BrowserContext, Page, Route

DOMAINS = {
    "encar": ("encar.com",),
    "mobile_de": ("mobile.de", "classistatic.de", "mdeimg.com", "ebayimg.com"),
}
CHALLENGE = re.compile(
    r"access denied|zugriff verweigert|captcha|verify you are human|security check|"
    r"비정상적인 접근|접근이 제한|client-verification/(?:blocked|challenge)",
    re.I,
)
LOCATION_RESTRICTION = re.compile(r"not\s+available\s+from\s+your\s+current\s+location", re.I)

SNAPSHOT = """({source, detail}) => {
    const snippets = [];
    const add = element => { if (element) snippets.push(element.outerHTML); };
    if (source === 'encar') {
        if (!detail) {
            document.querySelectorAll('a[href*="/cars/detail/"]').forEach(add);
        } else {
            add(document.querySelector('h3'));
            document.querySelectorAll('dl').forEach(dl => {
                if (dl.textContent.includes('주행거리')) add(dl);
            });
            document.querySelectorAll('li').forEach(li => {
                const label = li.querySelector(':scope > strong');
                const facts = /^(배기량|변속기|색상|지역|연식|주행거리|연료)$/;
                if (label && facts.test(label.textContent)) {
                    add(li);
                }
            });
            add(document.querySelector('[data-intl-currency]'));
            document.querySelectorAll('img[src*="/carpicture/"],meta[property="og:image"]')
                .forEach(add);
        }
    } else {
        document.querySelectorAll('script[type="application/ld+json"]').forEach(add);
        if (detail) {
            document.querySelectorAll('dl').forEach(add);
            add(document.querySelector('h1'));
        }
    }
    const empty = source === 'encar'
        ? /검색 결과가 없습니다|차량이 없습니다|검색된 차량이 없습니다/
        : /Keine Fahrzeuge gefunden|Keine Suchergebnisse/i;
    if (!detail && empty.test(document.body.innerText)) snippets.push('<p>'+(
        source === 'encar' ? '검색 결과가 없습니다' : 'Keine Fahrzeuge gefunden')+'</p>');
    return snippets.join('');
}"""


def allowed_browser_request(url: str, source: str) -> bool:
    try:
        validate_public_url(url)
        host = urlsplit(url).hostname or ""
        return any(host == suffix or host.endswith("." + suffix) for suffix in DOMAINS[source])
    except (ValueError, KeyError):
        return False


def ensure_available(source: str, url: str, text: str, status: int = 200) -> None:
    if source == "mobile_de" and LOCATION_RESTRICTION.search(text[:3000]):
        raise ProviderAccessRestricted("mobile.de недоступен из текущего местоположения")
    if status in {401, 403, 429, 439} or CHALLENGE.search(url + "\n" + text[:3000]):
        raise ProviderAccessRestricted(
            f"{source} ограничил доступ (HTTP {status}) или запросил проверку"
        )
    if status >= 400:
        raise ProviderUnavailable(f"{source} недоступен (HTTP {status})")


def search_url(source: str, filters: CarSearchFilters) -> str:
    if source == "encar":
        brand = next(
            (
                label
                for label, value in BRANDS.items()
                if value.casefold() == (filters.brand or "").casefold()
            ),
            None,
        )
        action = "(And.Hidden.N._.CarType.A."
        if brand:
            action += "_.Manufacturer." + brand + "."
            model = filters.model or ""
            # Verified on the public BMW X5 results page. Other model taxonomies
            # are filtered locally until their site-specific keys are confirmed.
            if brand == "BMW" and re.fullmatch(r"X[1-7]", model, re.I):
                action += "_.ModelGroup." + model.upper() + "."
        payload = {
            "type": "car",
            "action": action + ")",
            "toggle": {},
            "layer": "",
            "sort": "MobileModifiedDate",
        }
        return "https://car.encar.com/list/car?" + urlencode(
            {"page": 1, "search": json.dumps(payload, ensure_ascii=False)}
        )
    brand = (filters.brand or "").casefold().replace(" ", "-")
    model = (filters.model or "").casefold().replace(" ", "-")
    if re.fullmatch(r"[a-z0-9][a-z0-9-]*", brand) and re.fullmatch(r"[a-z0-9][a-z0-9-]*", model):
        return f"https://suchen.mobile.de/auto/{brand}-{model}.html"
    return "https://suchen.mobile.de/fahrzeuge/search.html?vc=Car&isSearchRequest=true"


@asynccontextmanager
async def open_browser(source: str) -> AsyncIterator["BrowserContext"]:
    from playwright.async_api import async_playwright

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        try:
            context = await browser.new_context(
                locale="ko-KR" if source == "encar" else "de-DE",
                timezone_id="Asia/Seoul" if source == "encar" else None,
                extra_http_headers={"Accept-Language": "ko"} if source == "encar" else None,
                service_workers="block",
            )

            async def guard(route: "Route") -> None:
                if not allowed_browser_request(
                    route.request.url, source
                ) or route.request.resource_type in {"image", "media", "font"}:
                    await route.abort()
                    return
                await route.continue_()

            await context.route("**/*", guard)
            yield context
        finally:
            await browser.close()


async def load_page(page: "Page", source: str, url: str, *, detail: bool) -> str:
    from playwright.async_api import TimeoutError as BrowserTimeoutError

    response = await page.goto(url, wait_until="domcontentloaded", timeout=25000)
    if response is None:
        raise ProviderUnavailable(f"{source} не вернул страницу")
    title = await page.title()
    if source == "mobile_de":
        title += "\n" + (await page.locator("body").inner_text())[:3000]
    ensure_available(source, page.url, title, response.status)
    if not allowed_browser_request(page.url, source) or urlsplit(page.url).hostname not in (
        {"car.encar.com", "fem.encar.com", "www.encar.com"}
        if source == "encar"
        else {"suchen.mobile.de", "www.mobile.de", "mobile.de"}
    ):
        raise ProviderUnavailable(f"{source} перенаправил на неподдерживаемый адрес")
    await page.wait_for_function(
        r"""({source, detail}) => {
        const text = document.body?.innerText || '';
        const blocked = /access denied|zugriff verweigert|captcha|비정상적인 접근/i;
        const locationDenied = /not\s+available\s+from\s+your\s+current\s+location/i;
        if (blocked.test(text.slice(0,3000)) || locationDenied.test(text.slice(0,3000)))
            return true;
        if (source === 'encar') {
            if (detail) return !!document.querySelector('h3') &&
                !!document.querySelector('[data-intl-currency-amount]');
            return !!document.querySelector('a[href*="/cars/detail/"]') ||
                /검색 결과가 없습니다|차량이 없습니다/.test(text);
        }
        return [...document.querySelectorAll('script[type="application/ld+json"]')]
            .some(e => /"@type"\s*:\s*"(Car|Vehicle|Product)"/.test(e.textContent)) ||
            /Keine Fahrzeuge gefunden|Keine Suchergebnisse/i.test(text);
    }""",
        arg={"source": source, "detail": detail},
        timeout=15000,
    )
    ensure_available(
        source,
        page.url,
        await page.title() + "\n" + (await page.locator("body").inner_text())[:3000],
    )
    optional_details_unavailable = False
    if source == "encar" and detail:
        button = page.get_by_role("button", name="자세히", exact=True)
        if await button.count():
            try:
                await button.first.click(timeout=5000)
                # Wait for actual specifications rather than an optional modal title.
                await page.wait_for_function(
                    """() => [...document.querySelectorAll('li')]
                    .some(li => {
                        const label = li.querySelector(':scope > strong');
                        const value = li.querySelector(':scope > span');
                        return label && value && value.textContent.trim() &&
                            /^(배기량|변속기)$/.test(label.textContent.trim());
                    })""",
                    timeout=5000,
                )
            except BrowserTimeoutError:
                optional_details_unavailable = True
                ensure_available(
                    source,
                    page.url,
                    await page.title() + "\n" + (await page.locator("body").inner_text())[:3000],
                )
    html = await page.evaluate(SNAPSHOT, {"source": source, "detail": detail})
    if optional_details_unavailable and isinstance(html, str):
        html += '<span data-details-unavailable="true"></span>'
    if not isinstance(html, str) or len(html.encode("utf-8")) > 3_000_000:
        raise ProviderUnavailable(f"{source}: превышен допустимый размер данных")
    return html


class PlaywrightMarketplaceBrowser:
    def __init__(self, source: str) -> None:
        if source not in DOMAINS:
            raise ValueError("Unknown browser marketplace")
        self.source = source

    def _parse(self, html: str, url: str, seed: CarListing | None = None) -> list[CarListing]:
        parser = parse_encar_html if self.source == "encar" else parse_mobile_de_html
        return parser(html, page_url=url, seed=seed)

    async def _read(
        self, context: "BrowserContext", url: str, seed: CarListing | None = None
    ) -> CarListing:
        from playwright.async_api import Error as BrowserError

        page = await context.new_page()
        try:
            html = await load_page(page, self.source, url, detail=True)
            listings = self._parse(html, page.url, seed)
            for car in listings:
                if car.source_url == url:
                    return car
            raise ProviderUnavailable(f"{self.source} не вернул запрошенное объявление")
        except ValueError as exc:
            raise ProviderUnavailable(f"Изменилась разметка карточки {self.source}") from exc
        except (BrowserError, TimeoutError) as exc:
            raise ProviderUnavailable(
                f"{self.source}: не удалось загрузить карточку ({type(exc).__name__})"
            ) from exc
        finally:
            await page.close()

    async def get_listing(self, url: str) -> CarListing:
        try:
            async with asyncio.timeout(43), open_browser(self.source) as context:
                return await self._read(context, url)
        except ProviderUnavailable:
            raise
        except Exception as exc:
            raise ProviderUnavailable(
                f"Не удалось прочитать публичную карточку {self.source} через Playwright"
            ) from exc

    async def search(self, filters: CarSearchFilters) -> list[CarListing]:
        try:
            async with asyncio.timeout(110), open_browser(self.source) as context:
                page = await context.new_page()
                html = await load_page(
                    page, self.source, search_url(self.source, filters), detail=False
                )
                listings = self._parse(html, page.url)
                await page.close()
                base_filters = filters.model_copy(
                    update={
                        "fuel_type": None,
                        "transmission": None,
                        "color": None,
                        "engine_volume_cm3": None,
                        "power_hp": None,
                    }
                )
                candidates = [car for car in listings if matches(car, base_filters)]
                semaphore = asyncio.Semaphore(2)
                restricted = asyncio.Event()

                async def enrich(car: CarListing) -> CarListing:
                    async with semaphore:
                        if not car.source_url or restricted.is_set():
                            return car
                        try:
                            return await self._read(context, car.source_url, car)
                        except ProviderAccessRestricted:
                            restricted.set()
                            raise
                        except ProviderUnavailable:
                            return car

                async with asyncio.TaskGroup() as group:
                    tasks = [group.create_task(enrich(car)) for car in candidates[:8]]
                return [task.result() for task in tasks] + candidates[8:]
        except ExceptionGroup as exc:
            for error in exc.exceptions:
                if isinstance(error, ProviderAccessRestricted):
                    raise error from exc
            raise ProviderUnavailable(f"Не удалось прочитать карточки {self.source}") from exc
        except ProviderUnavailable:
            raise
        except Exception as exc:
            raise ProviderUnavailable(f"Поиск {self.source} через Playwright недоступен") from exc
