"""Public API version boundaries and infrastructure probe routing."""


async def test_v1_endpoints_require_authentication(client):
    profile = await client.get("/api/v1/me")
    assert profile.status_code == 200
    assert profile.json()["telegram_id"] == 102
    denied = await client.get("/api/v1/me", headers={"X-API-Key": "invalid"})
    assert denied.status_code == 401


async def test_unversioned_and_unknown_api_versions_are_not_exposed(client):
    for endpoint in ("/me", "/requests", "/users", "/api/v2/me"):
        assert (await client.get(endpoint)).status_code == 404


async def test_probes_remain_unversioned_and_public(client):
    for endpoint, expected in (("/health", "ok"), ("/ready", "ready")):
        response = await client.get(endpoint, headers={"X-API-Key": "invalid"})
        assert response.status_code == 200
        assert response.json()["status"] == expected
    assert (await client.get("/api/v1/health")).status_code == 404


async def test_openapi_exposes_only_v1_application_routes(client):
    schema = (await client.get("/openapi.json")).json()
    paths = set(schema["paths"])
    assert paths - {"/health", "/ready"}
    assert all(path.startswith("/api/v1/") for path in paths - {"/health", "/ready"})
    assert "/api/v1/requests/{request_id}/proposals/{proposal_id}/pdf" in paths
