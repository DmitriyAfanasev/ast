"""Public mobile.de JSON-LD vehicles and explicit German technical-data labels."""

import re
from typing import Any
from urllib.parse import parse_qsl, urlsplit

from bs4 import BeautifulSoup

from app.domain.errors import InvalidListing
from app.domain.publication import publication_date_iso
from app.domain.schemas import CarListing
from app.domain.urls import validate_public_url
from app.parsers.base import JsonLdParser, mask_contacts, walk_json_objects
from app.parsers.location import parse_city
from app.parsers.normalization import normalize_listing

HOSTS = {"mobile.de", "www.mobile.de", "suchen.mobile.de"}
LABELS = {
    "Kilometerstand",
    "Getriebe",
    "Kraftstoffart",
    "Farbe",
    "Hubraum",
    "Leistung",
    "Erstzulassung",
    "Inserat online seit",
    "Online seit",
    "Anzahl der Türen",
    "Anzahl Sitzplätze",
    "Schadstoffklasse",
    "Umweltplakette",
    "Fahrzeugzustand",
}


def validate_listing_url(url: str) -> str:
    url = validate_public_url(url, HOSTS)
    parts = urlsplit(url)
    pairs = parse_qsl(parts.query, keep_blank_values=True)
    allowed = {"id", "ref", "refId", "refsrp", "searchId", "scopeId", "action", "vc", "s"}
    if parts.path != "/fahrzeuge/details.html" or any(
        key not in allowed and not key.startswith("utm_") for key, _ in pairs
    ):
        raise InvalidListing("Нужна прямая ссылка suchen.mobile.de/fahrzeuge/details.html?id=ID")
    ids = [value for key, value in pairs if key == "id"]
    if len(ids) != 1 or not re.fullmatch(r"[0-9]{1,20}", ids[0]):
        raise InvalidListing("mobile.de: некорректный ID объявления")
    return f"https://suchen.mobile.de/fahrzeuge/details.html?id={ids[0]}"


def _name(value: Any) -> Any:
    return value.get("name") if isinstance(value, dict) else value


def _photos(images: Any) -> list[str]:
    result = []
    for item in images if isinstance(images, list) else [images]:
        value = item.get("contentUrl", item.get("url")) if isinstance(item, dict) else item
        if not isinstance(value, str):
            continue
        try:
            value = validate_public_url(value)
        except ValueError:
            continue
        host = urlsplit(value).hostname or ""
        if any(
            host == domain or host.endswith("." + domain)
            for domain in ("classistatic.de", "mobile.de", "mdeimg.com", "ebayimg.com")
        ):
            if value not in result:
                result.append(value)
    return result[:30]


def _engine(record: dict[str, Any], node: dict[str, Any]) -> None:
    engine = node.get("vehicleEngine")
    if not isinstance(engine, dict):
        return
    displacement = engine.get("engineDisplacement")
    if isinstance(displacement, dict):
        unit = str(displacement.get("unitText", displacement.get("unitCode", ""))).lower()
        if unit in {"cm3", "cm³", "cc", "cmq"}:
            record["engine_volume_cm3"] = displacement.get("value")
        elif unit in {"l", "ltr", "liter"}:
            record["extra"]["engine_volume_display"] = str(displacement.get("value")) + " l"
    power = engine.get("enginePower")
    if isinstance(power, dict):
        unit = str(power.get("unitText", power.get("unitCode", ""))).lower()
        if unit in {"kw", "kwt"}:
            record["power_kw"] = power.get("value")
        elif unit in {"ps", "hp"}:
            record["power_hp"] = power.get("value")


def _attributes(record: dict[str, Any], attributes: dict[str, str]) -> None:
    mapping = {
        "Kilometerstand": "mileage_km",
        "Getriebe": "transmission",
        "Kraftstoffart": "fuel_type",
        "Farbe": "color",
    }
    for label, field in mapping.items():
        if attributes.get(label):
            record[field] = attributes[label]
    if attributes.get("Hubraum"):
        match = re.fullmatch(r"([\d., ]+)\s*cm[³3]", attributes["Hubraum"])
        if match:
            record["engine_volume_cm3"] = match[1].replace(".", "").replace(" ", "")
    if attributes.get("Leistung"):
        match = re.search(r"([\d.,]+)\s*kW", attributes["Leistung"])
        if match:
            record["power_kw"] = match[1]
    if not record.get("year") and attributes.get("Erstzulassung"):
        match = re.search(r"\b((?:19|20)\d{2})\b", attributes["Erstzulassung"])
        if match:
            record["year"] = int(match[1])
    if not record.get("published_at"):
        record["published_at"] = publication_date_iso(
            attributes.get("Inserat online seit") or attributes.get("Online seit")
        )
    record["extra"]["attributes"] = attributes


def _record(node: dict[str, Any], page_url: str | None) -> dict[str, Any]:
    offer = node.get("offers", node)
    if not isinstance(offer, dict):
        raise InvalidListing("mobile.de: отсутствует цена")
    url = validate_listing_url(offer.get("url") or node.get("url") or page_url or "")
    brand, model = _name(node.get("brand")), _name(node.get("model"))
    title = node.get("name", "")
    if brand and not model and isinstance(title, str) and title.startswith(str(brand) + " "):
        model = title[len(brand) :].strip().split()[0]
    if not brand or not model:
        raise InvalidListing("mobile.de: отсутствуют марка и модель в публичной разметке")
    mileage = node.get("mileageFromOdometer")
    mileage_value = None
    if isinstance(mileage, dict) and mileage.get("value") is not None:
        unit = mileage.get("unitCode")
        if unit not in {"KMT", "SMI"}:
            raise InvalidListing("mobile.de: неизвестная единица пробега")
        mileage_value = str(mileage["value"]) + (" miles" if unit == "SMI" else " km")
    place = offer.get("availableAtOrFrom") or {}
    seller = offer.get("seller", node.get("seller")) or {}
    address = place.get("address", seller.get("address", {})) if isinstance(place, dict) else {}
    if not isinstance(address, dict):
        address = {}
    country = address.get("addressCountry", "DE")
    if isinstance(country, dict):
        country = country.get("identifier", "DE")
    year = node.get("vehicleModelDate", node.get("productionDate"))
    if isinstance(year, str) and re.match(r"^\d{4}(?:-|$)", year):
        year = year[:4]
    record = {
        "external_id": urlsplit(url).query.removeprefix("id="),
        "source_url": url,
        "brand": brand,
        "model": model,
        "title": title,
        "price": offer["price"],
        "currency": offer.get("priceCurrency"),
        "country": country,
        "city": parse_city(address.get("addressLocality")),
        "year": year,
        "mileage_km": mileage_value,
        "color": node.get("color"),
        "fuel_type": node.get("fuelType"),
        "transmission": node.get("vehicleTransmission"),
        "photos": _photos(node.get("image", [])),
        "description_original": mask_contacts(str(node.get("description", ""))),
        "published_at": publication_date_iso(node.get("datePublished") or node.get("datePosted")),
        "source_updated_at": publication_date_iso(node.get("dateModified")),
        "extra": {"physical_location_verified": False},
        "provenance": {
            "provider": "mobile_de",
            "method": "public_browser",
            "verification": "seller_claims_unverified",
        },
    }
    _engine(record, node)
    return record


def parse_mobile_de_html(
    html: str, *, page_url: str | None = None, seed: CarListing | None = None
) -> list[CarListing]:
    parser = JsonLdParser()
    parser.feed(html)
    nodes = [node for doc in parser.documents for node in walk_json_objects(doc)]
    detail_url = (
        validate_listing_url(page_url)
        if page_url and "/fahrzeuge/details.html" in page_url
        else None
    )
    soup = BeautifulSoup(html, "html.parser")
    for hidden in soup.select('script, style, [hidden], [aria-hidden="true"]'):
        hidden.decompose()
    attributes = {}
    if detail_url:
        for label in soup.select("dt"):
            value = label.find_next_sibling("dd")
            if value and " ".join(label.get_text().split()) in LABELS:
                attributes[" ".join(label.get_text().split())] = " ".join(value.get_text().split())
    listings: dict[str, CarListing] = {}
    for node in nodes:
        if node.get("@type") not in ("Car", "Vehicle", "Product"):
            continue
        try:
            record = _record(node, detail_url)
            if detail_url and record["source_url"] != detail_url:
                continue
            properties = node.get("additionalProperty", [])
            if isinstance(properties, dict):
                properties = [properties]
            explicit = (
                {
                    str(p["name"]): str(p["value"])
                    for p in properties
                    if isinstance(p, dict)
                    and p.get("name") in LABELS
                    and p.get("value") is not None
                }
                if isinstance(properties, list)
                else {}
            )
            if detail_url:
                explicit.update(attributes)
            _attributes(record, explicit)
            car = normalize_listing(record, source="mobile_de")
            listings.setdefault(car.external_id, car)
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
    if listings:
        return list(listings.values())
    if not detail_url and (
        any(n.get("@type") == "AggregateOffer" and n.get("offers") == [] for n in nodes)
        or re.search(r"Keine Fahrzeuge gefunden|Keine Suchergebnisse", soup.get_text(), re.I)
    ):
        return []
    raise InvalidListing("В публичном HTML mobile.de не найдена поддерживаемая разметка объявлений")
