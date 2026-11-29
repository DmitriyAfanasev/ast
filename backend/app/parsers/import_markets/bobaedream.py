import re
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

from bs4 import Tag

from app.domain.errors import InvalidListing
from app.domain.schemas import CarSearchFilters
from app.domain.urls import validate_public_url
from app.parsers.encar import MODEL_IDENTITIES, korean_registration_year, korean_vehicle_identity
from app.parsers.import_markets.base import Market, attr, paired, photos, txt


class Bobaedream(Market):
    name, country, host = "bobaedream", "KR", "www.bobaedream.co.kr"
    search_path = "/cyber/CyberCar.php"
    card_selector = "li.product-item"
    empty_text = ("검색된 차량이 없습니다", "검색 결과가 없습니다")
    makers = {
        "BMW": 1,
        "Kia": 3,
        "Hyundai": 49,
        "Genesis": 1010,
        "Mercedes-Benz": 21,
        "Audi": 32,
        "Volkswagen": 44,
        "Lexus": 13,
        "Porsche": 43,
        "Land Rover": 12,
    }
    local_brands = {
        "미쯔오카": "Mitsuoka",
        "롤스로이스": "Rolls-Royce",
        "페라리": "Ferrari",
        "람보르기니": "Lamborghini",
        "닷지": "Dodge",
        "쉐보레": "Chevrolet",
        "르노코리아": "Renault",
        "KG모빌리티": "KG Mobility",
        "벤틀리": "Bentley",
    }

    def search_url(self, filters: CarSearchFilters) -> str:
        base = super().search_url(filters)
        params: dict[str, str] = {}
        maker = self.makers.get(filters.brand or "")
        if maker:
            params["maker_no"] = str(maker)
        if filters.model:
            params["search_txt"] = next(
                (
                    label
                    for label, (brand, model) in MODEL_IDENTITIES.items()
                    if model.casefold() == filters.model.casefold()
                    and (not filters.brand or brand.casefold() == filters.brand.casefold())
                ),
                filters.model,
            )
        return f"{base}?{urlencode(params)}" if params else base

    def link(self, url: str) -> tuple[str, str]:
        parts = urlsplit(validate_public_url(url, {self.host}))
        ids = parse_qs(parts.query, keep_blank_values=True).get("no", [])
        if (
            parts.path != "/cyber/CyberCar_view.php"
            or len(ids) != 1
            or not re.fullmatch("[0-9]{1,12}", ids[0])
        ):
            raise InvalidListing("Bobaedream: некорректный адрес автомобиля")
        return f"{self.origin}{parts.path}?no={ids[0]}", ids[0]

    def record(self, title: str, price: str, year: str) -> dict[str, Any] | None:
        if price in {
            "상담",
            "운용리스",
            "금융리스",
            "렌트",
            "리스",
            "판매완료",
            "계약",
            "팔림",
            "만료",
        }:
            return None
        if not re.fullmatch(r"[\d,]+\s*만원", price):
            raise InvalidListing("Bobaedream: неизвестная цена")
        label, _, model_text = title.partition(" ")
        if label in self.local_brands and model_text:
            brand = self.local_brands[label]
            model = re.sub(r"^(?:더 뉴|올 뉴|뉴) ", "", model_text).split()[0]
        else:
            brand, model = korean_vehicle_identity(title)
        model_year = re.search(r"(\d{2})년형", year)
        registered = re.match(r"(\d{4}|\d{2})[./]", year)
        value = model_year[1] if model_year else registered[1] if registered else ""
        parsed_year = korean_registration_year(value + "/") if value else None
        return dict(
            title=title, brand=brand, model=model, year=parsed_year, price=price, currency="KRW"
        )

    def card(self, root: Tag) -> dict[str, Any] | None:
        record = self.record(
            txt(root, "p.tit a"), txt(root, ".mode-cell.price"), txt(root, ".mode-cell.year")
        )
        if record:
            record.update(
                url=attr(root, "p.tit a", "href"),
                fuel_type=txt(root, ".mode-cell.fuel") or None,
                mileage_km=txt(root, ".mode-cell.km") or None,
                photos=photos(attr(root, ".thumb img", "src")),
            )
        return record

    def detail(self, root: Tag, url: str) -> dict[str, Any] | None:
        facts = paired(root, "th")
        record = self.record(
            txt(root, "h3.tit").removesuffix(" -"), txt(root, "span.price"), facts.get("연식", "")
        )
        if record:
            cc = re.match(r"([\d,]+)\s*cc", facts.get("배기량", ""), re.I)
            record.update(
                url=attr(root, 'meta[property="og:url"]', "content"),
                fuel_type=facts.get("연료"),
                transmission=facts.get("변속기"),
                color=facts.get("색상"),
                mileage_km=facts.get("주행거리"),
                engine_volume_cm3=cc[1] if cc else None,
                photos=photos(
                    *(
                        str(x.get("content", ""))
                        for x in root.select('meta[property="og:image"]')
                        if "/CyberCar/" in str(x.get("content"))
                    )
                ),
            )
        return record
