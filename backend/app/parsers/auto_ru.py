"""Public Auto.ru vehicle facts; missing facts remain unknown seller claims."""

import re
from html.parser import HTMLParser
from typing import Any
from urllib.parse import parse_qsl, urlsplit, urlunsplit

from bs4 import BeautifulSoup
from pydantic import JsonValue

from app.domain.errors import InvalidListing
from app.domain.publication import publication_date_iso
from app.domain.schemas import CarListing
from app.domain.urls import validate_public_url
from app.parsers.base import JsonLdParser, extract_vehicle_facts, mask_contacts, walk_json_objects
from app.parsers.location import parse_city
from app.parsers.normalization import normalize_listing

SALE_PATH = re.compile(
    r"/cars/used/sale/([a-z0-9_-]+)/([a-z0-9_-]+)/([0-9]{8,16}-[a-zA-Z0-9]{6,32})/"
)


def validate_listing_url(url: str) -> str:

    validate_public_url(url, {"auto.ru"})
    parts = urlsplit(url)
    if (
        parts.netloc != "auto.ru"
        or any(
            not (key.startswith("utm_") or key in {"from", "ysclid", "yclid"})
            for key, _ in parse_qsl(parts.query, keep_blank_values=True)
        )
        or not SALE_PATH.fullmatch(parts.path)
    ):
        raise InvalidListing("Нужна прямая HTTPS-ссылка auto.ru/cars/used/sale/ без параметров")
    return urlunsplit(("https", "auto.ru", parts.path, "", ""))


def sanitize_vehicle_data(value: JsonValue) -> JsonValue:
    # Retain source vehicle values, omit seller identity/contact and free text
    # (which can contain phone numbers). No full-page/session state is retained.
    if isinstance(value, dict):
        return {
            k: sanitize_vehicle_data(v)
            for k, v in value.items()
            if k
            not in {
                "seller",
                "creator",
                "author",
                "email",
                "telephone",
                "address",
                "contactPoint",
                "description",
            }
        }
    if isinstance(value, list):
        return [sanitize_vehicle_data(v) for v in value]
    return value


def extract_photo_urls(value: JsonValue) -> list[str]:

    result: dict[str | tuple[str, str], tuple[int, str]] = {}
    for item in value if isinstance(value, list) else [value]:
        url = item.get("contentUrl") if isinstance(item, dict) else item
        if not isinstance(url, str):
            continue
        try:
            url = validate_public_url(
                url, {"avatars.avto.ru", "avatars.mds.yandex.net", "photo.auto.ru"}
            )
        except ValueError:
            continue
        parts = urlsplit(url)
        size = re.fullmatch(r"(\d+)x(\d+)", parts.path.rsplit("/", 1)[-1])
        key = (parts.netloc, parts.path.rsplit("/", 1)[0]) if size else url
        score = int(size[1]) * int(size[2]) if size else 0
        if key not in result or score > result[key][0]:
            result[key] = (score, url)
    return [url for _, url in result.values()]


def parse_jsonld_listings(html: str) -> list[CarListing]:
    parser = JsonLdParser()
    parser.feed(html)
    listings: dict[str, CarListing] = {}
    recognized = False
    for doc in parser.documents:
        for node in walk_json_objects(doc):
            if node.get("@type") == "AggregateOffer" and isinstance(node.get("offers"), list):
                recognized = True
            if node.get("@type") not in {"Product", "Car", "Vehicle", "Offer"}:
                continue
            offer = node.get("offers", node)
            if not isinstance(offer, dict) or "price" not in offer:
                continue
            try:
                url = validate_listing_url(offer.get("url", node.get("url", "")))
                match = SALE_PATH.fullmatch(urlsplit(url).path)
                if match is None:
                    continue
                brand, model, external_id = match.groups()
                images = node.get("image", offer.get("image", []))
                title = node.get("name") or (
                    images.get("name") if isinstance(images, dict) else None
                )
                record = {
                    "external_id": external_id,
                    "url": url,
                    "make": node.get("brand", brand)
                    if isinstance(node.get("brand", brand), str)
                    else brand,
                    "model": model,
                    "title": title or f"{brand} {model}",
                    "price": offer["price"],
                    "currency": offer.get("priceCurrency"),
                    "country": "RU",
                    "year": node.get("productionDate"),
                    "color": node.get("color"),
                    "photos": extract_photo_urls(images),
                    "freshness": "unknown",
                    "published_at": publication_date_iso(
                        node.get("datePublished")
                        or node.get("datePosted")
                        or offer.get("datePublished")
                        or offer.get("datePosted")
                    ),
                    "source_updated_at": publication_date_iso(
                        node.get("dateModified") or offer.get("dateModified")
                    ),
                    "provenance": {
                        "provider": "auto_ru",
                        "method": "public_html",
                        "verification": "seller_claims_unverified",
                    },
                }
                listing = normalize_listing(record, source="auto_ru")
                listing.originals = {
                    key: sanitize_vehicle_data(value) for key, value in node.items()
                }
                # Product carries more facts than its nested Offer.
                listings.setdefault(external_id, listing)
                recognized = True
            except (ValueError, TypeError, KeyError):
                continue
    if not recognized:
        raise InvalidListing("В HTML Auto.ru не найдена поддерживаемая JSON-LD разметка объявлений")
    return list(listings.values())


class VehicleFactsParser(HTMLParser):
    """Read explicit vehicle DOM containers, never whole-page text/state."""

    def __init__(self) -> None:
        super().__init__()
        self.stack: list[dict[str, Any]] = []
        self.cards: dict[str, tuple[str, dict[str, str]]] = {}
        self.rows: list[str] = []
        self.attributes: dict[str, str] = {}
        self.description: list[str] = []
        self.equipment: list[str] = []
        self.heading: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        classes = (attributes.get("class") or "").split()
        prefixes = (
            "ListingItemUniversalSpecs-",
            "CardInfoSummarySimpleRow-",
            "CardInfoSummaryComplexRow-",
            "CardDescriptionHTML-",
            "CardInfoSummarySimpleRow__label-",
            "CardInfoSummarySimpleRow__content-",
            "CardInfoSummaryComplexRow__cellTitle-",
            "CardInfoSummaryComplexRow__cellValue-",
            "ListingItemUniversalSpecs__complectationValue-",
            "ListingItemUniversalSpecs__subtitle-",
            "CardComplectation__option-",
            "CardComplectation-",
            "CardOfferHead__title-",
            "CardHead__title",
        )
        kind = next((p for p in prefixes if any(c.startswith(p) for c in classes)), None)
        if tag == "li" and any(frame["kind"] == "CardComplectation-" for frame in self.stack):
            kind = "CardComplectation__option-"
        if tag not in {"img", "br", "hr", "input", "meta", "link", "source", "wbr"}:
            self.stack.append(
                {
                    "tag": tag,
                    "kind": kind,
                    "text": [],
                    "url": None,
                    "fields": {},
                    "blocked": tag in {"script", "style"}
                    or attributes.get("aria-hidden") == "true"
                    or "hidden" in attributes
                    or any("Tooltip" in c for c in classes),
                }
            )
        if tag == "a" and "ListingItemTitle__link" in classes:
            for frame in reversed(self.stack):
                if frame["kind"] == "ListingItemUniversalSpecs-":
                    frame["url"] = attributes.get("href")
                    break

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_data(self, text: str) -> None:
        if any(frame["blocked"] for frame in self.stack):
            return
        for frame in self.stack:
            if frame["kind"]:
                frame["text"].append(text)

    def handle_endtag(self, tag: str) -> None:
        index = next(
            (i for i in range(len(self.stack) - 1, -1, -1) if self.stack[i]["tag"] == tag), None
        )
        if index is None:
            return
        frames = self.stack[index:]
        del self.stack[index:]
        for frame in reversed(frames):
            kind = frame["kind"] or ""
            text = " ".join(" ".join(frame["text"]).split())
            if not text:
                continue
            if any(x in kind for x in ("__label-", "__cellTitle-")):
                role = "label"
            elif any(x in kind for x in ("__content-", "__cellValue-")):
                role = "value"
            else:
                role = kind
            for parent in reversed(self.stack):
                if parent["kind"]:
                    parent["fields"][role] = text
            if frame["url"]:
                self.cards[frame["url"]] = (text, frame["fields"])
            elif kind in {"CardInfoSummarySimpleRow-", "CardInfoSummaryComplexRow-"}:
                self.rows.append(text)
                fields = frame["fields"]
                if fields.get("label") and fields.get("value"):
                    self.attributes[fields["label"]] = fields["value"]
            elif kind == "CardDescriptionHTML-":
                self.description.append(mask_contacts(text))
            elif kind == "CardComplectation__option-":
                self.equipment.append(text)
            elif kind in {"CardOfferHead__title-", "CardHead__title"}:
                self.heading.append(text)


def parse_auto_ru_html(html: str) -> list[CarListing]:
    listings = parse_jsonld_listings(html)
    facts = VehicleFactsParser()
    facts.feed(html)
    # Detail facts belong to the primary vehicle, never recommendation Offers.
    primary = next(
        (item for item in listings if item.originals.get("@type") in ("Product", "Car", "Vehicle")),
        None,
    )
    locations = BeautifulSoup(html, "html.parser")
    for hidden in locations.select('script, style, [hidden], [aria-hidden="true"]'):
        hidden.decompose()
    cities = {}
    for location_card in locations.select(
        '.ListingItem, [class^="ListingItem-"], [class*=" ListingItem-"]'
    ):
        link = location_card.select_one("a.ListingItemTitle__link[href]")
        city_label = location_card.select_one(".MetroListPlace__regionName")
        if link and city_label:
            try:
                cities[validate_listing_url(str(link["href"]))] = parse_city(city_label.get_text())
            except ValueError:
                continue
    primary_city = locations.select_one(
        ".CardSellerNamePlace2__address .MetroListPlace__regionName"
    )
    for listing in listings:
        listing.city = cities.get(listing.source_url or "")
        if listing is primary and primary_city:
            listing.city = parse_city(primary_city.get_text())
        card = facts.cards.get(listing.source_url or "")
        attributes: dict[str, str] = {}
        text = None
        if card:
            text, fields = card
            subtitle = fields.get("ListingItemUniversalSpecs__subtitle-", "")
            equipment = fields.get("ListingItemUniversalSpecs__complectationValue-")
            if equipment:
                attributes["Комплектация"] = equipment
            if "•" in subtitle:
                attributes["Цвет"] = subtitle.rsplit("•", 1)[-1].strip()
        elif listing is primary:
            attributes = {key: value for key, value in facts.attributes.items()}
            text = " ".join(facts.rows + facts.heading)
            listing.description_original = "\n".join(facts.description)
            listing.equipment = list(dict.fromkeys(facts.equipment))
            if facts.heading:
                attributes["Заголовок"] = " ".join(facts.heading)
        if text:
            for key, value in extract_vehicle_facts(text).items():
                setattr(listing, key, value)
            liters = re.search(r"(\d+[.,]\d+)\s*л\b", text)
            if liters:
                listing.extra["engine_volume_display"] = liters[1].replace(".", ",") + " л"
            listing.originals["public_vehicle_specs"] = text
        if attributes.get("Цвет"):
            listing.color = attributes["Цвет"]
        if attributes.get("Комплектация"):
            listing.extra["equipment_display"] = attributes["Комплектация"]
        json_attributes: dict[str, JsonValue] = {key: value for key, value in attributes.items()}
        listing.extra["attributes"] = json_attributes
        listing.originals["public_vehicle_attributes"] = json_attributes
        listing.extra["country_assumption"] = "seller_market"
        listing.extra["physical_location_verified"] = False
    return listings
