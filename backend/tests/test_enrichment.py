from datetime import UTC, datetime, timedelta

from app.domain.schemas import CarListing
from app.services.enrichment import enrich_listing, has_recent_details, merge_listing_data


async def test_detail_fetch_ignores_search_filters_and_preserves_source_facts(monkeypatch):
    from app.services import enrichment

    summary = CarListing(
        source="auto_ru",
        external_id="1131534283-6c63e01c",
        source_url="https://auto.ru/cars/used/sale/bmw/x5/1131534283-6c63e01c/",
        brand="BMW",
        model="X5",
        country="RU",
        currency="RUB",
        price="1600000",
    )
    detail = summary.model_copy(
        update={
            "color": "black",
            "extra": {
                "engine_volume_display": "3,0 л",
                "attributes": {"Владельцы": "1 владелец", "ПТС": "Оригинал/Электронный"},
            },
            "engine_volume_cm3": None,
        }
    )
    calls = []

    async def resolve(url, settings=None):
        calls.append(url)
        return detail

    monkeypatch.setattr(enrichment, "resolve_listing", resolve)
    loaded = await enrich_listing(summary.model_dump(mode="json"))
    assert loaded["color"] == "black"
    assert loaded["extra"]["engine_volume_display"] == "3,0 л"
    assert loaded["engine_volume_cm3"] is None
    assert loaded["extra"]["attributes"]["Владельцы"] == "1 владелец"
    assert await enrich_listing(loaded) == loaded
    assert calls == [summary.source_url]


def test_search_summary_cannot_erase_saved_details_or_gallery():
    old = {
        "price": "1600000",
        "color": "black",
        "description_original": "Сервисная история",
        "photos": ["https://photo.auto.ru/a.jpg", "https://photo.auto.ru/b.jpg"],
        "extra": {
            "details_fetched_at": datetime.now(UTC).isoformat(),
            "attributes": {"Владельцы": "1 владелец"},
            "engine_volume_display": "3,0 л",
        },
    }
    summary = {
        "price": "1550000",
        "color": None,
        "description_original": "",
        "photos": ["https://photo.auto.ru/thumb.jpg"],
        "extra": {"attributes": {"Год выпуска": "2010"}},
    }
    merged = merge_listing_data(old, summary)
    assert merged["price"] == "1550000"
    assert merged["color"] == "black"
    assert merged["description_original"] == "Сервисная история"
    assert merged["photos"] == old["photos"]
    assert merged["extra"]["attributes"] == {"Владельцы": "1 владелец", "Год выпуска": "2010"}


def test_details_expire_and_naive_timestamps_are_not_trusted():
    assert not has_recent_details({"extra": {"details_fetched_at": datetime.now().isoformat()}})
    assert not has_recent_details(
        {"extra": {"details_fetched_at": (datetime.now(UTC) - timedelta(minutes=6)).isoformat()}}
    )
    assert not has_recent_details(
        {
            "extra": {
                "details_status": "partial",
                "details_fetched_at": datetime.now(UTC).isoformat(),
            }
        }
    )
