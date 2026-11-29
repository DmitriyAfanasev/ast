"""Visible public Encar vehicle cards and the user-opened vehicle facts panel."""

import re
from datetime import UTC, datetime
from urllib.parse import parse_qsl, urlsplit

from bs4 import BeautifulSoup, Tag

from app.domain.errors import InvalidListing
from app.domain.schemas import CarListing
from app.domain.urls import validate_public_url
from app.parsers.normalization import normalize_listing

HOSTS = {"encar.com", "www.encar.com", "fem.encar.com", "car.encar.com"}
BRANDS = {
    "BMW": "BMW",
    "벤츠": "Mercedes-Benz",
    "현대": "Hyundai",
    "기아": "Kia",
    "아우디": "Audi",
    "폭스바겐": "Volkswagen",
    "도요타": "Toyota",
    "토요타": "Toyota",
    "렉서스": "Lexus",
    "제네시스": "Genesis",
    "테슬라": "Tesla",
    "포르쉐": "Porsche",
    "랜드로버": "Land Rover",
    "볼보": "Volvo",
    "포드": "Ford",
    "지프": "Jeep",
    "미니": "MINI",
    "혼다": "Honda",
    "닛산": "Nissan",
    "푸조": "Peugeot",
    "쉐보레(GM대우)": "Chevrolet",
    "KG모빌리티(쌍용)": "KG Mobility",
    "르노코리아(삼성)": "Renault",
    "마세라티": "Maserati",
    "링컨": "Lincoln",
}
MODELS = {
    "1시리즈": "1 Series",
    "2시리즈": "2 Series",
    "3시리즈": "3 Series",
    "4시리즈": "4 Series",
    "5시리즈": "5 Series",
    "6시리즈": "6 Series",
    "7시리즈": "7 Series",
    "모델 Y": "Model Y",
    "모델 3": "Model 3",
}
CITIES = {
    "서울": "Seoul",
    "부산": "Busan",
    "대구": "Daegu",
    "인천": "Incheon",
    "대전": "Daejeon",
    "광주": "Gwangju",
    "울산": "Ulsan",
    "세종": "Sejong",
}
FUELS = {
    "가솔린": "petrol",
    "디젤": "diesel",
    "전기": "electric",
    "가솔린+전기": "hybrid",
    "디젤+전기": "hybrid",
    "LPG(일반인 구입)": "lpg",
}
COLORS = {
    "명은색": "silver",
    "은색": "silver",
    "흰색 계열": "white",
    "검정색 계열": "black",
    "갈색 계열": "brown",
    "베이지색 계열": "beige",
}
MODEL_IDENTITIES = {
    "아반떼": ("Hyundai", "Avante"),
    "그랜저": ("Hyundai", "Grandeur"),
    "쏘나타": ("Hyundai", "Sonata"),
    "투싼": ("Hyundai", "Tucson"),
    "싼타페": ("Hyundai", "Santa Fe"),
    "팰리세이드": ("Hyundai", "Palisade"),
    "스타리아": ("Hyundai", "Staria"),
    "코나": ("Hyundai", "Kona"),
    "넥쏘": ("Hyundai", "Nexo"),
    "아이오닉5": ("Hyundai", "Ioniq 5"),
    "쏘렌토": ("Kia", "Sorento"),
    "카니발": ("Kia", "Carnival"),
    "스포티지": ("Kia", "Sportage"),
    "셀토스": ("Kia", "Seltos"),
    "모닝": ("Kia", "Morning"),
    "레이": ("Kia", "Ray"),
    "니로": ("Kia", "Niro"),
    "모델 Y": ("Tesla", "Model Y"),
    "모델 3": ("Tesla", "Model 3"),
    "모델 S": ("Tesla", "Model S"),
    "모델 X": ("Tesla", "Model X"),
    "티구안": ("Volkswagen", "Tiguan"),
    "투아렉": ("Volkswagen", "Touareg"),
    "골프": ("Volkswagen", "Golf"),
    "제타": ("Volkswagen", "Jetta"),
    "디펜더": ("Land Rover", "Defender"),
    "레인지로버 스포츠": ("Land Rover", "Range Rover Sport"),
    "레인지로버": ("Land Rover", "Range Rover"),
    "디스커버리 스포츠": ("Land Rover", "Discovery Sport"),
    "디스커버리": ("Land Rover", "Discovery"),
    "캠리": ("Toyota", "Camry"),
    "프리우스": ("Toyota", "Prius"),
    "카이엔": ("Porsche", "Cayenne"),
    "마칸": ("Porsche", "Macan"),
    **{model: ("Genesis", model) for model in ("G70", "G80", "G90", "GV60", "GV70", "GV80")},
    **{
        model: ("Kia", model)
        for model in ("K3", "K5", "K7", "K8", "K9", "EV3", "EV4", "EV5", "EV6", "EV9")
    },
    **{model: ("Volvo", model) for model in ("XC40", "XC60", "XC90", "S60", "S90", "V60", "V90")},
}


def _catalog_identity(title: str) -> tuple[str, str] | None:
    title = re.sub(r"^(?:(?:디 올 뉴|올 뉴|더 뉴|베리 뉴|뉴)\s+)+", "", title)
    for label in sorted(MODEL_IDENTITIES, key=len, reverse=True):
        if title == label or title.startswith(label + " ") or title.startswith(label + "("):
            return MODEL_IDENTITIES[label]
    token = title.split("(", 1)[0].strip().split()[0] if title.strip() else ""
    if re.fullmatch(r"(?:X[1-7]|i[3-8]|iX[1-3]?|M[1-8]|[1-8]시리즈)", token):
        return "BMW", MODELS.get(token, token)
    if re.fullmatch(r"[A-Z]+-클래스", token):
        return "Mercedes-Benz", token.replace("-클래스", "-Class")
    if re.fullmatch(r"(?:A[1-8]|Q[2-8]|R8|RS[3-7])", token):
        return "Audi", token
    return None


def validate_listing_url(url: str) -> str:
    url = validate_public_url(url, HOSTS)
    parts = urlsplit(url)
    pairs = parse_qsl(parts.query, keep_blank_values=True)
    allowed = {"carid", "carId", "advClickPosition", "listAdvType", "type", "view_type", "pageid"}
    if any(key not in allowed and not key.startswith("utm_") for key, _ in pairs):
        raise InvalidListing("Encar: нужна прямая ссылка на автомобиль")
    match = re.fullmatch(r"/cars/detail/(\d{6,12})/?", parts.path)
    ids = [value for key, value in pairs if key in {"carid", "carId"}]
    if match and not ids:
        external_id = match[1]
    elif parts.path == "/dc/dc_cardetailview.do" and len(ids) == 1:
        external_id = ids[0]
    else:
        raise InvalidListing("Encar: не удалось определить ID автомобиля")
    if not re.fullmatch(r"\d{6,12}", external_id, re.ASCII):
        raise InvalidListing("Encar: некорректный ID автомобиля")
    return f"https://fem.encar.com/cars/detail/{external_id}"


def _text(tag: Tag | None) -> str:
    return " ".join(tag.get_text(" ", strip=True).split()) if tag else ""


def korean_vehicle_identity(title: str, seed: CarListing | None = None) -> tuple[str, str]:
    if seed:
        return seed.brand, seed.model
    for label, brand in BRANDS.items():
        if title.startswith(label + " "):
            model = title[len(label) :].strip().split("(", 1)[0].strip()
            if not model:
                raise InvalidListing("Encar: не указана модель автомобиля")
            catalog = _catalog_identity(model)
            if catalog and catalog[0] == brand:
                return catalog
            model = next((v for k, v in MODELS.items() if model.startswith(k)), model.split()[0])
            return brand, model
    # Detail headings omit the manufacturer. Resolve only known catalogue models,
    # or use the explicit identity read from this same vehicle's search card.
    catalog = _catalog_identity(title)
    if catalog:
        return catalog
    raise InvalidListing("Encar: не удалось определить марку и модель из публичных данных")


def korean_registration_year(label: str) -> int | None:
    match = re.search(r"(?<!\d)(\d{2,4})(?:/|년)", label)
    if not match:
        return None
    year = int(match[1])
    if year < 100:
        year += 2000 if year <= datetime.now(UTC).year % 100 + 1 else 1900
    return year


def _photos(soup: Tag) -> list[str]:
    result = []
    for image in soup.select('img[src], meta[property="og:image"]'):
        value = image.get("src") or image.get("content")
        if not isinstance(value, str):
            continue
        try:
            value = validate_public_url(value, {"ci.encar.com"})
        except ValueError:
            continue
        if urlsplit(value).path.startswith("/carpicture/") and value not in result:
            result.append(value)
    return result[:30]


def _listing(
    soup: Tag, url: str, title: str, facts: dict[str, str], seed: CarListing | None = None
) -> CarListing:
    brand, model = korean_vehicle_identity(title, seed)
    price = soup.select_one("[data-intl-currency-amount]")
    if price is None:
        raise InvalidListing("Encar: не найдена цена автомобиля")
    if re.search(r"리스|렌트", _text(price.parent)):
        raise InvalidListing("Encar: лизинговая цена не является ценой покупки автомобиля")
    region = facts.get("지역", str(seed.extra.get("region", "")) if seed else "")
    record = seed.model_dump(mode="json") if seed else {}
    record.update(
        {
            "external_id": url.rsplit("/", 1)[-1],
            "source_url": url,
            "brand": brand,
            "model": model,
            "title": title
            if any(title.startswith(label + " ") for label in BRANDS)
            else f"{brand} {title}",
            "price": price.get("data-intl-currency-amount"),
            "currency": "KRW",
            "country": "KR",
            "city": CITIES.get(region) if "지역" in facts else (seed.city if seed else None),
            "year": korean_registration_year(facts.get("연식", ""))
            or (seed.year if seed else None),
            "mileage_km": facts.get("주행거리") or (seed.mileage_km if seed else None),
            "fuel_type": FUELS.get(facts.get("연료", ""), facts.get("연료"))
            or (seed.fuel_type if seed else None),
            "transmission": facts.get("변속기") or (seed.transmission if seed else None),
            "color": COLORS.get(facts.get("색상", ""), facts.get("색상"))
            or (seed.color if seed else None),
            "photos": _photos(soup) or (seed.photos if seed else []),
            "extra": {
                "attributes": facts,
                "region": region,
                "registration_date_display": facts.get("연식"),
                "physical_location_verified": False,
            },
            "provenance": {
                "provider": "encar",
                "method": "public_browser",
                "verification": "seller_claims_unverified",
            },
        }
    )
    if facts.get("배기량"):
        cc = re.fullmatch(r"([\d,]+)\s*cc", facts["배기량"], re.I)
        if cc:
            record["engine_volume_cm3"] = cc[1].replace(",", "")
    if soup.select_one("[data-details-unavailable]") is not None:
        record["extra"]["details_status"] = "partial"
    return normalize_listing(record, source="encar")


def parse_encar_html(
    html: str, *, page_url: str | None = None, seed: CarListing | None = None
) -> list[CarListing]:
    soup = BeautifulSoup(html, "html.parser")
    for hidden in soup.select('script, style, [hidden], [aria-hidden="true"]'):
        hidden.decompose()
    if page_url and re.search(r"/cars/detail/|/dc/dc_cardetailview.do", urlsplit(page_url).path):
        url = validate_listing_url(page_url)
        if seed and seed.source_url != url:
            raise InvalidListing("Encar вернул другое объявление")
        facts = {}
        for fact_label in soup.select("dt"):
            value = fact_label.find_next_sibling("dd")
            if value and _text(fact_label) in {"연식", "주행거리", "연료"}:
                facts[_text(fact_label)] = _text(value).replace("연형정보", "").strip()
        for item in soup.select("li"):
            label, value = item.find("strong", recursive=False), item.find("span", recursive=False)
            if (
                label
                and value
                and _text(label) in {"배기량", "변속기", "색상", "지역", "연식", "주행거리", "연료"}
            ):
                facts[_text(label)] = _text(value)
        heading = soup.select_one("h3")
        title = _text(heading)
        return [_listing(soup, url, title, facts, seed)]
    listings: dict[str, CarListing] = {}
    excluded = False
    for card in soup.select('a[href*="/cars/detail/"]'):
        heading = card.select_one('strong[class*="_name__"]')
        info = card.select('ul[class*="_info__"] > li')
        price = card.select_one("[data-intl-currency-amount]")
        if not heading or len(info) < 4 or price is None:
            continue
        if re.search(r"리스|렌트|계약중", _text(price.parent)):
            excluded = True
            continue
        try:
            url = validate_listing_url(str(card["href"]))
            facts = dict(
                zip(("연식", "주행거리", "연료", "지역"), map(_text, info[:4]), strict=True)
            )
            color = card.select_one('[class*="_seat_color__"]')
            if color:
                facts["색상"] = _text(color)
            listings[url] = _listing(card, url, _text(heading), facts)
        except (ValueError, TypeError, KeyError):
            continue
    if listings:
        return list(listings.values())
    if excluded or re.search(
        r"검색 결과가 없습니다|차량이 없습니다|검색된 차량이 없습니다", soup.get_text()
    ):
        return []
    raise InvalidListing("В публичном HTML Encar не найдены поддерживаемые объявления")
