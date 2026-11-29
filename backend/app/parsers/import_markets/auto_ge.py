import re
from typing import Any

from bs4 import Tag

from app.domain.errors import InvalidListing
from app.domain.schemas import CarSearchFilters
from app.parsers.import_markets.base import Market, attr, photos, slug, txt


class AutoGe(Market):
    name, country, host = "auto_ge", "GE", "www.auto.ge"
    search_path = "/en/auto.html"
    path_pattern = r"/(?:en/|ru/)?auto/(?:[a-z0-9_-]+/){1,5}[a-z0-9_-]+-([0-9]+)\.html"
    card_selector = "article.item"
    empty_text = ("No listings found", "There are no listings")

    def link(self, url: str) -> tuple[str, str]:
        canonical, eid = super().link(url)
        path = re.sub(r"^/(?:ru/|en/)?auto/", "/en/auto/", canonical[len(self.origin) :])
        return self.origin + path, eid

    def search_url(self, filters: CarSearchFilters) -> str:
        brand, model = slug(filters.brand), slug(filters.model)
        if not brand:
            return super().search_url(filters)
        base = f"{self.origin}/en/auto/{brand}/"
        if model:
            series = {"bmw": ("x", "xseries"), "mazda": ("cx-", "cxseries")}
            prefix, group = series.get(brand, ("", ""))
            if group and model.startswith(prefix):
                return f"{base}{group}/{model}/"
            if brand in {"porsche", "toyota", "hyundai", "nissan", "honda"}:
                return f"{base}{model}/"
        return base

    def record(self, title: str, price: str) -> dict[str, Any]:
        parts = [part.strip() for part in title.split(",")]
        amount = re.fullmatch(r"([\d,]+(?:\.\d{1,2})?)\s*([$₾])", price)
        if len(parts) < 2 or not amount:
            raise InvalidListing("Auto.ge: отсутствует модель или цена")
        return dict(
            title=title,
            brand=parts[0],
            model=parts[-1],
            price=amount[1].replace(",", ""),
            currency={"$": "USD", "₾": "GEL"}[amount[2]],
        )

    def card(self, root: Tag) -> dict[str, Any] | None:
        fields = [el.get_text(strip=True) for el in root.select("li.fields span")]
        if "Sale" not in fields:
            if any(x in fields for x in ("Rent", "Rental")):
                return None
            raise InvalidListing("Auto.ge: неизвестный тип объявления")
        record = self.record(txt(root, "li.title a"), txt(root, ".price-tag"))
        year = next((x for x in fields if re.fullmatch("[0-9]{4}", x)), None)
        mileage = next(
            (x for x in fields if re.fullmatch(r"[\d,. ]+\s*(?:km|mi|miles)", x, re.I)), None
        )
        city = (
            fields[-1]
            if fields
            and fields[-1] not in {year, mileage, "Sale", "Before Customs", "Customs Passed"}
            else None
        )
        record.update(
            url=attr(root, "li.title a", "href"),
            year=year,
            mileage_km=mileage,
            city=city,
            photos=photos(attr(root, ".picture img", "src")),
        )
        return record

    def detail(self, root: Tag, url: str) -> dict[str, Any] | None:
        if txt(root, "#df_field_sale_rent .value") != "Sale":
            return None
        record = self.record(txt(root, "h1"), txt(root, "#df_field_price > span"))
        record.update(
            url=attr(root, 'meta[property="og:url"]', "content"),
            year=txt(root, "#df_field_built .value") or None,
            mileage_km=txt(root, "#df_field_mileage .value") or None,
            fuel_type=txt(root, "#df_field_fuel .value") or None,
            transmission=txt(root, "#df_field_transmission .value") or None,
            city=txt(root, "#df_field_town .value") or None,
            color=txt(root, "#df_field_color .value") or None,
            photos=photos(
                *(str(x.get("content", "")) for x in root.select('meta[property="og:image"]'))
            ),
        )
        return record
