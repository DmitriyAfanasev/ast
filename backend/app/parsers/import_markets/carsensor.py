import json
import re
import unicodedata
from decimal import Decimal
from typing import Any
from urllib.parse import quote_plus

from bs4 import Tag

from app.domain.errors import InvalidListing
from app.domain.schemas import CarSearchFilters
from app.parsers.import_markets.base import Market, attr, paired, photos, txt

BRANDS = {
    "日産": "Nissan",
    "トヨタ": "Toyota",
    "ホンダ": "Honda",
    "マツダ": "Mazda",
    "レクサス": "Lexus",
    "スズキ": "Suzuki",
    "三菱": "Mitsubishi",
    "ダイハツ": "Daihatsu",
    "スバル": "Subaru",
    "メルセデス・ベンツ": "Mercedes-Benz",
    "ポルシェ": "Porsche",
    "アウディ": "Audi",
    "フォルクスワーゲン": "Volkswagen",
    "ミニ": "MINI",
    "ボルボ": "Volvo",
}
MODELS = {
    "エルグランド": "Elgrand",
    "プリウス": "Prius",
    "カムリ": "Camry",
    "フィット": "Fit",
    "ランドクルーザー": "Land Cruiser",
    "ハリアー": "Harrier",
    "アルファード": "Alphard",
    "ノート": "Note",
    "フォレスター": "Forester",
    "アクア": "Aqua",
    "デミオ": "Demio",
    "アテンザ": "Atenza",
    "アクセラ": "Axela",
    "ヴェゼル": "Vezel",
    "フリード": "Freed",
}


class Carsensor(Market):
    name, country, host = "carsensor", "JP", "www.carsensor.net"
    search_path = "/usedcar/"
    path_pattern = r"/usedcar/detail/([A-Z]{2}[0-9]{8,12})/index\.html"
    card_selector = ".cassette"
    empty_text = ("該当する中古車がありません", "検索条件に該当する物件はありません")

    def search_url(self, filters: CarSearchFilters) -> str:
        words = []
        for value, table in ((filters.brand, BRANDS), (filters.model, MODELS)):
            if value:
                words.append(
                    next(
                        (jp for jp, en in table.items() if value.casefold() == en.casefold()), value
                    )
                )
        if words:
            return (
                f"{self.origin}/usedcar/freeword/{quote_plus(' '.join(words), safe='')}/index.html"
            )
        return super().search_url(filters)

    def record(
        self, brand: str, model: str, price: str, facts: dict[str, str]
    ) -> dict[str, Any] | None:
        if price in {"応談", "価格応談"}:
            return None
        amount = re.fullmatch(r"([\d,.]+)万円", re.sub(r"\s", "", price))
        if not amount:
            raise InvalidListing("Car Sensor: отсутствует цена автомобиля")
        km = re.search(r"([\d,.]+)\s*(万)?\s*km", facts.get("走行距離", ""), re.I)
        year = re.search(r"\d{4}", facts.get("年式", ""))
        cc = re.fullmatch(r"([\d,]+)cc", facts.get("排気量", ""), re.I)
        brand, model = (unicodedata.normalize("NFKC", v) for v in (brand, model))
        return dict(
            brand=BRANDS.get(brand, brand),
            model=MODELS.get(model, model),
            title=f"{brand} {model}",
            price=str(Decimal(amount[1].replace(",", "")) * 10000),
            currency="JPY",
            year=year[0] if year else None,
            mileage_km=str(Decimal(km[1].replace(",", "")) * (10000 if km[2] else 1))
            if km
            else None,
            engine_volume_cm3=cc[1] if cc else None,
        )

    def card(self, root: Tag) -> dict[str, Any] | None:
        title = txt(root, ".cassetteMain__title a")
        model = title.split("\xa0", 1)[0].strip()
        record = self.record(
            txt(root, ".cassetteMain__carInfoContainer > p"),
            model,
            txt(root, ".basePrice__content"),
            paired(root, "dt"),
        )
        if record:
            record.update(
                url=attr(root, ".cassetteMain__title a", "href"),
                city=txt(root, ".cassetteSub__area p:nth-child(2)") or None,
                photos=photos(
                    attr(root, ".cassetteMain__mainImg img", "data-original"),
                    attr(root, ".cassetteMain__mainImg img", "src"),
                ),
            )
        return record

    def detail(self, root: Tag, url: str) -> dict[str, Any] | None:
        heading = root.select_one("h1.title1")
        if not heading:
            return None
        for script in root.select('script[type="application/ld+json"]'):
            doc = json.loads(script.get_text())
            for node in doc if isinstance(doc, list) else [doc]:
                if node.get("@type") != "Product":
                    continue
                brand, model = node["brand"]
                facts = paired(root, "th")
                for box in root.select(".specWrap__box"):
                    facts[txt(box, ".specWrap__box__title")] = txt(
                        box, ".specWrap__box__num"
                    ) + txt(box, ".specWrap__boxUnit")
                record = self.record(
                    brand["name"], model["name"], txt(root, ".basePrice__price"), facts
                )
                if record:
                    record.update(
                        url=attr(root, 'link[rel="canonical"]', "href"),
                        photos=photos(attr(root, 'meta[property="og:image"]', "content")),
                    )
                return record
        return None
