import httpx
import pytest
from app.domain.schemas import CarSearchFilters
from app.providers.base import ProviderUnavailable
from app.providers.mobile import MobileProvider


@pytest.mark.parametrize("status", [302, 401, 403, 429, 503])
async def test_mobile_http_error_is_unavailable_and_does_not_expose_credentials(status):
    calls = []

    def reply(request):
        calls.append(request)
        return httpx.Response(status, headers={"Location": "https://other.example/secret"})

    provider = MobileProvider(
        enabled=True,
        mobile_api_username="private-user",
        mobile_api_password="private-password",
        transport=httpx.MockTransport(reply),
    )
    with pytest.raises(ProviderUnavailable) as error:
        await provider.search(CarSearchFilters())
    assert str(status) in str(error.value)
    assert "private-user" not in str(error.value) and "private-password" not in str(error.value)
    assert len(calls) == 1
    assert calls[0].url.host == "services.mobile.de"


@pytest.mark.parametrize("kind", ["timeout", "invalid_json", "bad_schema"])
async def test_mobile_transport_and_payload_errors_are_unavailable(kind):
    def reply(request):
        if kind == "timeout":
            raise httpx.ReadTimeout("simulated", request=request)
        if kind == "invalid_json":
            return httpx.Response(200, text="not-json")
        return httpx.Response(200, json={"ads": [{}]})

    provider = MobileProvider(
        enabled=True,
        mobile_api_username="test",
        mobile_api_password="test",
        transport=httpx.MockTransport(reply),
    )
    with pytest.raises(ProviderUnavailable, match="validation failed"):
        await provider.search(CarSearchFilters())


async def test_disabled_mobile_never_attempts_network():
    def unexpected(request):
        pytest.fail("Disabled provider attempted a network request")

    with pytest.raises(ProviderUnavailable, match="explicit enablement"):
        await MobileProvider(transport=httpx.MockTransport(unexpected)).search(CarSearchFilters())


@pytest.mark.parametrize(
    "filters", [{"price_min": "10000", "currency": "USD"}, {"countries": ["FR"]}]
)
async def test_unsupported_mobile_filters_raise_specific_error_before_network(filters):
    from app.domain.errors import InvalidProviderFilters

    provider = MobileProvider(
        enabled=True,
        mobile_api_username="test",
        mobile_api_password="test",
        transport=httpx.MockTransport(
            lambda request: pytest.fail("Invalid filters reached the network")
        ),
    )
    with pytest.raises(InvalidProviderFilters):
        await provider.search(CarSearchFilters(**filters))


@pytest.mark.parametrize("status", [401, 403, 429])
async def test_mobile_api_access_restriction_stops_automatic_retries(status):
    from app.providers.base import ProviderAccessRestricted

    api = MobileProvider(
        enabled=True,
        mobile_api_username="test",
        mobile_api_password="test",
        transport=httpx.MockTransport(lambda _: httpx.Response(status)),
    )
    with pytest.raises(ProviderAccessRestricted):
        await api.search(CarSearchFilters())
    with pytest.raises(ProviderAccessRestricted):
        await api.get_listing("123")
