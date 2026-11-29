from app.providers.base import ProviderUnavailable


async def test_api_authentication_and_request_isolation(client):
    assert (await client.get("/api/v1/me", headers={"X-API-Key": "wrong"})).status_code == 401
    created = await client.post(
        "/api/v1/requests", json={"filters": {"make": "BMW", "model": "X5"}}
    )
    assert created.status_code == 201, created.text
    request_id = created.json()["id"]
    assert (await client.get(f"/api/v1/requests/{request_id}")).status_code == 200
    outsider = {"X-Telegram-ID": "103"}
    assert (await client.get(f"/api/v1/requests/{request_id}", headers=outsider)).status_code == 403
    assert (await client.get("/api/v1/requests", headers=outsider)).json() == []
    assert (
        await client.get(f"/api/v1/requests/{request_id}", headers={"X-Telegram-ID": "101"})
    ).status_code == 200


async def test_api_user_management_requires_admin_and_block_takes_effect(client):
    body = {"telegram_id": 104, "name": "New employee", "role": "manager"}
    assert (await client.post("/api/v1/users", json=body)).status_code == 403
    created = await client.post("/api/v1/users", json=body, headers={"X-Telegram-ID": "101"})
    assert created.status_code == 201, created.text
    assert (await client.get("/api/v1/me", headers={"X-Telegram-ID": "104"})).status_code == 200
    response = await client.patch(
        f"/api/v1/users/{created.json()['id']}",
        json={"active": False},
        headers={"X-Telegram-ID": "101"},
    )
    assert response.status_code == 200
    assert (await client.get("/api/v1/me", headers={"X-Telegram-ID": "104"})).status_code == 403


async def test_api_rejects_inverted_filter_ranges(client):
    response = await client.post(
        "/api/v1/requests", json={"filters": {"year_min": 2025, "year_max": 2020}}
    )
    assert response.status_code == 422


async def test_api_search_submission_is_idempotent_while_pending(client, monkeypatch):
    from app.tasks.search import search_source

    submitted = []
    monkeypatch.setattr(search_source, "delay", submitted.append)
    response = await client.post("/api/v1/requests", json={"filters": {}})
    request_id = response.json()["id"]
    first = await client.post(f"/api/v1/requests/{request_id}/search")
    second = await client.post(f"/api/v1/requests/{request_id}/search")
    assert first.status_code == second.status_code == 202
    assert first.json()["id"] == second.json()["id"]
    assert len(submitted) == 1
    detail = (await client.get(f"/api/v1/requests/{request_id}")).json()
    assert len(detail["source_tasks"]) == 1
    assert detail["source_tasks"][0]["source"] == "fixture"


async def test_listing_details_refresh_checks_access_and_persists_independent_facts(
    client, session, monkeypatch
):
    from app.domain.schemas import CarListing as ListingSchema
    from app.services import enrichment
    from app.services.listings import store_listing

    request_id = (await client.post("/api/v1/requests", json={"filters": {"brand": "BMW"}})).json()[
        "id"
    ]
    summary = ListingSchema(
        source="auto_ru",
        external_id="1131534283-6c63e01c",
        source_url="https://auto.ru/cars/used/sale/bmw/x5/1131534283-6c63e01c/",
        brand="BMW",
        model="X5",
        country="RU",
        currency="RUB",
        price="1600000",
    )
    listing = await store_listing(session, request_id, summary.model_dump(mode="json"))
    await session.commit()
    url = f"/api/v1/requests/{request_id}/listings/{listing.id}"
    calls = []

    async def resolve(source_url, settings=None):
        calls.append(source_url)
        return summary.model_copy(
            update={
                "color": "black",
                "extra": {
                    "engine_volume_display": "3,0 л",
                    "attributes": {"Привод": "Полный", "Владельцы": "1 владелец"},
                },
            }
        )

    monkeypatch.setattr(enrichment, "resolve_listing", resolve)
    denied = await client.get(url, params={"refresh": "true"}, headers={"X-Telegram-ID": "103"})
    assert denied.status_code == 403 and not calls
    old = await client.get(url)
    assert old.json()["color"] is None and not calls
    response = await client.get(url, params={"refresh": "true"})
    assert response.status_code == 200, response.text
    details = response.json()
    assert details["color"] == "black"
    assert details["extra"]["attributes"]["Привод"] == "Полный"
    assert details["extra"]["engine_volume_display"] == "3,0 л"
    assert details["engine_volume_cm3"] is None
    again = await client.get(url, params={"refresh": "true"})
    assert again.status_code == 200 and len(calls) == 1
    assert (await client.get(url)).json()["color"] == "black"


async def test_listing_refresh_failure_keeps_saved_card(client, session, monkeypatch):
    from app.domain.schemas import CarListing as ListingSchema
    from app.services import enrichment
    from app.services.listings import store_listing

    request_id = (await client.post("/api/v1/requests", json={"filters": {}})).json()["id"]
    summary = ListingSchema(
        source="auto_ru",
        external_id="1131534283-6c63e01c",
        source_url="https://auto.ru/cars/used/sale/bmw/x5/1131534283-6c63e01c/",
        brand="BMW",
        model="X5",
        country="RU",
        currency="RUB",
        price="1600000",
        color="black",
    )
    listing = await store_listing(session, request_id, summary.model_dump(mode="json"))
    await session.commit()

    async def fail(url, settings=None):
        raise ProviderUnavailable("upstream unavailable")

    monkeypatch.setattr(enrichment, "resolve_listing", fail)
    response = await client.get(
        f"/api/v1/requests/{request_id}/listings/{listing.id}", params={"refresh": "true"}
    )
    assert response.status_code == 200
    assert response.json()["color"] == "black"
    assert "сохранённые" in response.json()["enrichment_warning"]
