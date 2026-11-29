from app.core.config import get_settings
from app.providers.auto_ru import AutoRuProvider
from app.providers.avito import AvitoProvider
from app.providers.base import Provider, ProviderUnavailable
from app.providers.drom import DromProvider
from app.providers.encar import EncarProvider
from app.providers.import_markets import MARKETS, ImportMarketProvider
from app.providers.mobile import MobileProvider
from app.providers.mobile_de import MobileDeProvider, MobileDeSearchApi
from app.providers.unavailable import UnavailableProvider


def configured_mobile_de(username: str, password: str, enabled: bool) -> MobileDeProvider:
    if enabled and username and password:
        api = MobileProvider(
            mobile_api_username=username, mobile_api_password=password, enabled=True
        )
        return MobileDeProvider(browser=MobileDeSearchApi(api))
    return MobileDeProvider()


class ProviderRegistry:
    def __init__(
        self,
        *,
        mobile_api_username: str = "",
        mobile_api_password: str = "",
        mobile_enabled: bool | None = None,
    ):
        settings = get_settings()
        if mobile_enabled is None:
            mobile_enabled = settings.mobile_enabled
        mobile_api_username = mobile_api_username or settings.mobile_api_username
        mobile_api_password = mobile_api_password or settings.mobile_api_password
        self.providers: dict[str, Provider] = {
            "mobile": MobileProvider(
                mobile_api_username=mobile_api_username,
                mobile_api_password=mobile_api_password,
                enabled=mobile_enabled,
            ),
            "autoscout24": UnavailableProvider(
                "autoscout24", "authorized search integration not configured"
            ),
            **{name: ImportMarketProvider(name) for name in MARKETS},
            "encar": EncarProvider(),
            "mobile_de": configured_mobile_de(
                mobile_api_username, mobile_api_password, mobile_enabled
            ),
            "avito": AvitoProvider(),
            "auto_ru": AutoRuProvider(),
            "drom": DromProvider(),
            "beforward": UnavailableProvider("beforward", "authorized data feed required"),
            "dongchedi": UnavailableProvider("dongchedi", "authorized data feed required"),
            "dubizzle": UnavailableProvider("dubizzle", "authorized data feed required"),
        }

    def get_provider(self, name: str) -> Provider:
        if name == "mock":
            raise ProviderUnavailable("mock: synthetic runtime provider removed; use auto_ru")
        key = {
            "mobile.de": "mobile_de",
            "encor": "encar",
            "encar.com": "encar",
            "auto.ru": "auto_ru",
            "autoru": "auto_ru",
        }.get(name, name)
        try:
            return self.providers[key]
        except KeyError as exc:
            raise ProviderUnavailable(f"unknown provider: {name}") from exc

    def list_providers(self) -> list[str]:
        return list(self.providers)


def get_provider(
    name: str,
    *,
    mobile_api_username: str = "",
    mobile_api_password: str = "",
    mobile_enabled: bool | None = None,
) -> Provider:
    return ProviderRegistry(
        mobile_api_username=mobile_api_username,
        mobile_api_password=mobile_api_password,
        mobile_enabled=mobile_enabled,
    ).get_provider(name)
