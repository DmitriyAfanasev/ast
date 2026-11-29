import json
import re
from typing import Any

from bs4 import Tag

from app.domain.errors import InvalidListing
from app.domain.schemas import CarSearchFilters
from app.domain.taxonomy import split_brand_model
from app.parsers.base import extract_vehicle_facts
from app.parsers.import_markets.base import Market, attr, photos, slug, txt


class Kufar(Market):
    name, country, host = "kufar", "BY", "auto.kufar.by"
    search_path = "/l/cars"
    path_pattern = r"/vi/(?:cars/)?([0-9]{1,16})"
    card_selector = 'a[href*="/vi/cars/"]'
    empty_text = ("По вашему запросу ничего не найдено", "Объявлений не найдено")

    def link(self, url: str) -> tuple[str, str]:
        _, eid = super().link(url)
        return f"{self.origin}/vi/cars/{eid}", eid

    def search_url(self, filters: CarSearchFilters) -> str:
        base = super().search_url(filters)
        brand, model = slug(filters.brand), slug(filters.model)
        return base + "/" + "-".join(filter(None, (brand, model))) if brand else base

    def card(self, root: Tag) -> dict[str, Any] | None:
        title = txt(root, "h2")
        brand, model = split_brand_model(title)
        if not model:
            brand, _, model = title.partition(" ")
        model = re.split(r"\s+(?:[IVX]+(?:\s|$)|\(|Рестайлинг)", model, maxsplit=1)[0].strip()
        price = txt(root, '[data-testid="card-price"]')
        if price in {"Договорная", "Цена договорная"}:
            return None
        amount = re.fullmatch(r"([\d\s]+(?:[,.]\d{1,2})?)\s*р\.", price)
        if not amount:
            raise InvalidListing("Kufar: неизвестная цена")
        description = txt(root, '[class$="_description"]')
        year = re.search(r"\b(\d{4})\s*г\.", description)
        facts = extract_vehicle_facts(" ".join(description.split()))
        return dict(
            url=str(root.get("href")),
            brand=brand,
            model=model,
            title=title,
            price=amount[1].replace(",", "."),
            currency="BYN",
            year=year[1] if year else None,
            city=txt(root, '[class$="__region"]').split(",")[0] or None,
            photos=photos(attr(root, "img", "src")),
            **facts,
        )

    def detail(self, root: Tag, url: str) -> dict[str, Any] | None:
        fields = {
            str(label.get("data-name")): value.get_text(" ", strip=True)
            for label in root.select('[class*="parameter_label"][data-name]')
            if (value := label.find_next_sibling("div"))
        }
        for script in root.select('script[type="application/ld+json"]'):
            node = json.loads(script.get_text())
            if not isinstance(node, dict) or node.get("@type") != "Product":
                continue
            offer = node["offers"]
            if offer["priceCurrency"] != "BYN" or self.link(offer["url"])[0] != url:
                continue
            return dict(
                url=url,
                title=node.get("name"),
                brand=fields["cars_brand_v2"],
                model=fields["cars_model_v2"],
                price=offer["price"],
                currency="BYN",
                year=fields.get("regdate"),
                mileage_km=fields.get("mileage"),
                transmission=fields.get("cars_gearbox"),
                fuel_type=fields.get("cars_engine"),
                city=txt(root, '[data-name="ad_region_listing"]').split(",")[0] or None,
                photos=photos(node.get("image", "")),
            )
        return None
