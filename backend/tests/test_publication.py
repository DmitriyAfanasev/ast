import json
from datetime import UTC, datetime, timedelta

import pytest
from app.domain.enums import ListingSort
from app.domain.publication import parse_publication_date, publication_sort_key
from app.domain.schemas import CarListing
from app.services.catalog import sort_listings
from app.services.listings import store_listing

NOW = datetime(2026, 11, 26, 12, tzinfo=UTC)


@pytest.mark.parametrize(
    "value,expected",
    [
        ("2026-11-25T15:30:00+03:00", datetime(2026, 11, 25, 12, 30, tzinfo=UTC)),
        ("2026-11-25", datetime(2026, 11, 25, tzinfo=UTC)),
        ("26.10.2026", datetime(2026, 10, 26, tzinfo=UTC)),
        ("25 ноября 2026", datetime(2026, 11, 25, tzinfo=UTC)),
        ("сегодня", datetime(2026, 11, 26, tzinfo=UTC)),
        ("вчера в 15:30", datetime(2026, 11, 25, tzinfo=UTC)),
        ("2 дня назад", NOW - timedelta(days=2)),
        (None, None),
        ("неизвестно", None),
        ("31.02.2026", None),
        ("2026-11-25T15:30:00", None),
    ],
)
def test_source_dates_are_parsed_without_inventing_unknown_dates(value, expected):
    assert parse_publication_date(value, now=NOW) == expected


def test_month_without_year_rolls_back_at_new_year():
    assert parse_publication_date("31 декабря", now=datetime(2027, 1, 2, tzinfo=UTC)) == (
        datetime(2026, 12, 31, tzinfo=UTC)
    )


def test_recency_orders_recent_then_old_then_unknown_and_does_not_use_fetch_time():
    rows = [
        {"id": "unknown", "fetched_at": NOW.isoformat(), "source_updated_at": NOW.isoformat()},
        {"id": "old", "published_at": (NOW - timedelta(days=60)).isoformat()},
        {"id": "boundary", "published_at": (NOW - timedelta(days=30)).isoformat()},
        {"id": "today", "published_at": NOW.isoformat()},
        {"id": "future", "published_at": (NOW + timedelta(days=1)).isoformat()},
    ]
    rows.sort(key=lambda r: publication_sort_key(r.get("published_at"), now=NOW))
    assert [r["id"] for r in rows][:3] == ["today", "boundary", "old"]
    assert {r["id"] for r in rows[3:]} == {"unknown", "future"}


def test_publication_timestamp_requires_timezone():
    with pytest.raises(ValueError, match="timezone"):
        CarListing(
            source="test",
            external_id="1",
            brand="Toyota",
            model="Camry",
            price=100,
            currency="RUB",
            country="RU",
            published_at=datetime(2026, 1, 1),
        )


def test_explicit_budget_sort_still_works():
    rows = [
        {"price": "200", "estimate": {"total_rub": "200"}, "published_at": NOW.isoformat()},
        {"price": "100", "estimate": {"total_rub": "100"}, "published_at": None},
    ]
    sort_listings(rows, ListingSort.BUDGET, [])
    assert rows[0]["price"] == "100"


async def seed(client, session, publications):
    rid = (await client.post("/api/v1/requests", json={"filters": {}})).json()["id"]
    for index, published in enumerate(publications):
        car = CarListing(
            source=f"source_{index % 2}",
            external_id=str(index),
            brand="Toyota",
            model="Camry",
            country="RU",
            currency="RUB",
            price=1000000 + index * 1000,
            published_at=published,
        )
        await store_listing(session, rid, car.model_dump(mode="json"))
    await session.commit()
    return f"/api/v1/requests/{rid}/listings"


async def test_api_default_sort_uses_publication_across_sources_before_pagination(client, session):
    now = datetime.now(UTC)
    url = await seed(
        client, session, [None, now - timedelta(days=60), now - timedelta(days=5), now]
    )
    first = (await client.get(url, params={"page_size": 2})).json()
    second = (await client.get(url, params={"page_size": 2, "page": 2})).json()
    assert [r["external_id"] for r in first["items"]] == ["3", "2"]
    assert [r["external_id"] for r in second["items"]] == ["1", "0"]
    assert first["total"] == 4
    assert first["publication_summary"] == {"recent": 2, "older": 1, "unknown": 1}
    budget = (await client.get(url, params={"sort": "budget"})).json()
    assert budget["items"][0]["external_id"] == "0"


async def test_source_filter_counts_and_pages_the_whole_request(client, session):
    now = datetime.now(UTC)
    url = await seed(client, session, [None, now, now - timedelta(days=60), now])
    await seed(client, session, [None] * 6)
    params = {"source": "source_0", "page_size": 1}
    first = (await client.get(url, params=params)).json()
    last = (await client.get(url, params={**params, "page": 2})).json()
    assert first["items"][0]["external_id"] == "2"
    assert last["items"][0]["external_id"] == "0"
    assert first["total"] == last["total"] == 2
    assert first["source_counts"] == {"source_0": 2, "source_1": 2}
    assert first["publication_summary"] == {"recent": 0, "older": 1, "unknown": 1}
    empty = (await client.get(url, params={"source": "absent"})).json()
    assert empty["total"] == 0 and empty["items"] == []
    assert empty["source_counts"] == first["source_counts"]


async def test_api_keeps_old_listings_when_no_recent_ones_exist(client, session):
    now = datetime.now(UTC)
    url = await seed(client, session, [now - timedelta(days=90), now - timedelta(days=45)])
    result = (await client.get(url)).json()
    assert [r["external_id"] for r in result["items"]] == ["1", "0"]
    assert result["publication_summary"] == {"recent": 0, "older": 2, "unknown": 0}


def test_auto_ru_keeps_publication_and_update_dates_separate():
    from app.parsers.auto_ru import parse_auto_ru_html

    node = {
        "@type": "Product",
        "brand": "BMW",
        "datePublished": "2026-10-01",
        "dateModified": "2026-11-25T10:00:00Z",
        "offers": {
            "url": "https://auto.ru/cars/used/sale/bmw/x5/1234567890-abcdef12/",
            "price": 1000000,
            "priceCurrency": "RUB",
        },
    }
    (car,) = parse_auto_ru_html(
        '<script type="application/ld+json">' + json.dumps(node) + "</script>"
    )
    assert car.published_at == datetime(2026, 10, 1, tzinfo=UTC)
    assert car.source_updated_at == datetime(2026, 11, 25, 10, tzinfo=UTC)
