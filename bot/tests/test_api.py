import asyncio
from dataclasses import replace

import httpx
import pytest

from telegram_bot.api import (
    APIError,
    Backend,
    BackendConfigurationError,
    Settings,
    identifier,
    items,
    path,
)

SETTINGS = Settings("token", "secret", "https://backend.test/api/v1", "redis://localhost/0")


@pytest.mark.parametrize(
    "backend_url,expected_path",
    [
        ("https://backend.test", "/api/v1/me"),
        ("https://backend.test/", "/api/v1/me"),
        ("https://backend.test/ast", "/ast/api/v1/me"),
        ("https://backend.test/api/v1", "/api/v1/me"),
        ("https://backend.test/ast/api/v1/", "/ast/api/v1/me"),
    ],
)
async def test_backend_targets_v1_with_deployment_prefix_preserved(backend_url, expected_path):
    requests = []

    def respond(request):
        requests.append(request)
        return httpx.Response(200, json={"id": "employee"})

    api = Backend(replace(SETTINGS, backend_url=backend_url), httpx.MockTransport(respond))
    try:
        assert await api.call(101, "GET", "me") == {"id": "employee"}
        assert requests[0].url.path == expected_path
    finally:
        await api.close()


async def test_user_headers_are_isolated_and_api_prefix_preserved():
    requests = []

    def respond(request):
        requests.append(request)
        return httpx.Response(200, json={"id": "ok"})

    api = Backend(SETTINGS, httpx.MockTransport(respond))
    try:
        await asyncio.gather(
            api.call(101, "GET", "/requests"),
            api.call(202, "POST", "requests", json={"filters": {"budget_rub": "3000000"}}),
        )
        assert {r.headers["X-Telegram-ID"] for r in requests} == {"101", "202"}
        assert all(r.headers["X-API-Key"] == "secret" for r in requests)
        assert all(r.url.path == "/api/v1/requests" for r in requests)
    finally:
        await api.close()


async def test_missing_profile_route_reports_backend_configuration_error():
    calls = []

    def respond(request):
        calls.append(request)
        return httpx.Response(404, text="secret-internal-error")

    api = Backend(SETTINGS, httpx.MockTransport(respond))
    try:
        with pytest.raises(BackendConfigurationError, match="проверки доступа") as error:
            await api.call(101, "GET", "me")
        assert "Объект не найден" not in str(error.value)
        assert "secret" not in str(error.value)
        assert len(calls) == 1
        assert calls[0].url.path == "/api/v1/me"
    finally:
        await api.close()


@pytest.mark.parametrize("status", [401, 403, 404, 409, 422, 429, 500, 503])
async def test_http_errors_are_safe_and_writes_not_retried(status):
    calls = []

    def respond(request):
        calls.append(request)
        return httpx.Response(status, text="secret-internal-error")

    api = Backend(SETTINGS, httpx.MockTransport(respond))
    try:
        with pytest.raises(APIError) as error:
            await api.call(42, "POST", "requests")
        assert "secret" not in str(error.value)
        assert len(calls) == 1
    finally:
        await api.close()


@pytest.mark.parametrize(
    "content,valid", [(b"%PDF-1.4 test", True), (b"<html>error</html>", False)]
)
async def test_authenticated_pdf(content, valid):
    api = Backend(
        SETTINGS, httpx.MockTransport(lambda request: httpx.Response(200, content=content))
    )
    try:
        if valid:
            assert await api.call(42, "GET", "requests/r/proposals/p/pdf", pdf=True) == content
        else:
            with pytest.raises(APIError):
                await api.call(42, "GET", "requests/r/proposals/p/pdf", pdf=True)
    finally:
        await api.close()


async def test_timeout_and_invalid_json():
    def timeout(request):
        raise httpx.ReadTimeout("private", request=request)

    api = Backend(SETTINGS, httpx.MockTransport(timeout))
    try:
        with pytest.raises(APIError):
            await api.call(42, "POST", "requests")
    finally:
        await api.close()
    api = Backend(
        SETTINGS, httpx.MockTransport(lambda request: httpx.Response(200, text="not-json"))
    )
    try:
        with pytest.raises(APIError):
            await api.call(42, "GET", "requests")
    finally:
        await api.close()


def test_response_shapes_and_identifier_encoding():
    assert items({"items": [{"id": "one"}]}) == [{"id": "one"}]
    assert items([{"id": "one"}]) == [{"id": "one"}]
    assert path("requests", "a/b") == "requests/a%2Fb"
    with pytest.raises(APIError):
        identifier({})
    with pytest.raises(APIError):
        items({"unexpected": []})


def test_settings_required(monkeypatch):
    for name in ("BOT_TOKEN", "API_KEY", "BACKEND_URL", "REDIS_URL"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(ValueError, match="BOT_TOKEN"):
        Settings.from_env()


async def test_invalid_proxy_environment_is_ignored(monkeypatch):
    for name in (
        "ALL_PROXY",
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "all_proxy",
        "http_proxy",
        "https_proxy",
    ):
        monkeypatch.setenv(name, "socks://invalid-local-proxy:9")
    api = Backend(SETTINGS)
    try:
        assert api.client.trust_env is False
    finally:
        await api.close()
