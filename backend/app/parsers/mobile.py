"""Parser for mobile.de new JSON media type; consumes authorized API responses only."""

from typing import Any

from app.domain.errors import InvalidListing
from app.domain.schemas import CarListing
from app.parsers.location import parse_city
from app.parsers.normalization import normalize_listing


def extract_reference_key(value: Any) -> Any:
    return value.get("key") if isinstance(value, dict) else value


def parse_mobile_ad(ad: dict[str, Any]) -> CarListing:
    vehicle = ad
    price = ad.get("price", {})
    seller = ad.get("seller", {})
    address = seller.get("address", {})
    # The search API's new JSON format uses price.consumerPriceGross and
    # firstRegistration (YYYYMM). Missing required fields fail visibly.
    registration = vehicle.get("firstRegistration")
    make = extract_reference_key(vehicle.get("make"))
    model = extract_reference_key(vehicle.get("model"))
    record = {
        "external_id": str(ad["mobileAdId"]),
        "make": make,
        "model": model,
        "title": ad.get("modelDescription") or f"{make} {model}",
        "price": price.get("consumerPriceGross", price.get("dealerPriceGross")),
        "currency": extract_reference_key(price.get("currency")),
        "country": extract_reference_key(address.get("country")),
        "city": parse_city(address.get("city")),
        "year": int(str(registration)[:4]) if registration else None,
        "mileage_km": vehicle.get("mileage"),
        "fuel": extract_reference_key(vehicle.get("fuel")),
        "transmission": extract_reference_key(vehicle.get("gearbox")),
        "engine_cc": vehicle.get("cubicCapacity"),
        "power_kw": vehicle.get("power"),
        "description_original": ad.get("plainTextDescription", ""),
        "source_updated_at": ad.get("modificationDate"),
        "url": f"https://suchen.mobile.de/fahrzeuge/details.html?id={int(ad['mobileAdId'])}",
        "provenance": {
            "provider": "mobile",
            "method": "authorized_api",
            "verification": "seller_claims_unverified",
        },
    }
    listing = normalize_listing(record, source="mobile")
    listing.originals = ad
    return listing


def parse_mobile_response(payload: dict[str, Any]) -> list[CarListing]:
    ads = payload.get("ads")
    if not isinstance(ads, list):
        raise InvalidListing("mobile API response must contain an ads list")
    return [parse_mobile_ad(ad) for ad in ads]
