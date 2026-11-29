import json
import re
from typing import Any
from urllib.parse import parse_qs, urlsplit

from bs4 import Tag

from app.domain.errors import InvalidListing
from app.domain.schemas import CarSearchFilters
from app.domain.urls import validate_public_url
from app.parsers.import_markets.base import Market, attr, photos, slug, txt


class ISeeCars(Market):
    name, country, host = "iseecars", "US", "www.iseecars.com"
    search_path = "/cars-for-sale"
    card_selector = ".article-search-result[data-listing-eid]"
    empty_text = ("No cars found", "No listings found")

    def search_url(self, filters: CarSearchFilters) -> str:
        make, model = slug(filters.brand), slug(filters.model)
        if make and model:
            return f"{self.origin}/used_cars-t5989-used-{make}-{model}-for-sale"
        if make:
            return f"{self.origin}/used_cars-t5997-used-{make}-for-sale"
        return super().search_url(filters)

    def link(self, url: str) -> tuple[str, str]:
        parts = urlsplit(validate_public_url(url, {self.host}))
        params = parse_qs(parts.query or urlsplit(url).fragment, keep_blank_values=True)
        ids = params.get("id", [])
        if (
            parts.path != self.search_path
            or set(params) != {"id"}
            or len(ids) != 1
            or not re.fullmatch(r"[A-Za-z0-9_-]{12,80}={0,2}", ids[0])
        ):
            raise InvalidListing("iSeeCars: нужна ссылка на автомобиль с ID")
        return f"{self.origin}{self.search_path}?id={ids[0]}", ids[0]

    def card(self, root: Tag) -> dict[str, Any]:
        schema = root.find_previous_sibling()
        if not schema or schema.get("type") != "application/ld+json":
            raise InvalidListing("iSeeCars: отсутствует описание машины")
        car = json.loads(schema.get_text())
        if car.get("@type") != "Vehicle" or car["offers"]["priceCurrency"] != "USD":
            raise InvalidListing("iSeeCars: неизвестный тип объявления")
        title = car["name"]
        year = re.match(r"^(\d{4}) ", title)
        miles = re.search(r"\b([\d,]+)\s+mi(?:les)?\b", title, re.I)
        place = txt(root, ".card__list-info li:last-child")
        return dict(
            url=f"{self.search_path}?id={root['data-listing-eid']}",
            title=title,
            brand=car["brand"],
            model=car["model"],
            price=car["offers"]["price"],
            currency="USD",
            year=year[1] if year else None,
            color=car.get("color"),
            mileage_km=miles[1] + " miles" if miles else None,
            city=place.rsplit(",", 1)[0] if re.fullmatch(r".+, [A-Z]{2}", place) else None,
            photos=photos(attr(root, ".card__image img", "src")),
        )

    def detail(self, root: Tag, url: str) -> dict[str, Any] | None:
        _, eid = self.link(url)
        card = root.select_one(f'.article-search-result[data-listing-eid="{eid}"]')
        return self.card(card) if card else None
