from urllib.parse import urlsplit

from app.core.config import Settings, get_settings
from app.domain.schemas import CarListing
from app.domain.urls import validate_public_url
from app.llm.translation import translate_listing
from app.parsers.drom import validate_listing_url as validate_drom_url
from app.providers.auto_ru import AutoRuProvider
from app.providers.avito import AvitoProvider
from app.providers.base import ProviderUnavailable
from app.providers.drom import DromProvider
from app.providers.encar import EncarProvider
from app.providers.import_markets import MARKET_HOSTS, ImportMarketProvider
from app.providers.registry import configured_mobile_de

SUPPORTED_HOSTS = {
    "mobile.de",
    "www.mobile.de",
    "suchen.mobile.de",
    "encar.com",
    "www.encar.com",
    "fem.encar.com",
    "car.encar.com",
    "avito.ru",
    "www.avito.ru",
    "auto.ru",
    "www.auto.ru",
    "drom.ru",
    "www.drom.ru",
    "auto.drom.ru",
}


async def resolve_listing(url: str, settings: Settings | None = None) -> CarListing:
    settings = settings or get_settings()
    parts = urlsplit(validate_public_url(url))
    host = parts.hostname
    if host in MARKET_HOSTS:
        try:
            listing = await ImportMarketProvider(MARKET_HOSTS[host]).get_listing_by_url(url)
            return await translate_listing(listing, settings)
        except ProviderUnavailable as e:
            raise ProviderUnavailable(f"Ошибка {host}: {e}") from e
    if host and (host == "drom.ru" or host.endswith(".drom.ru")):
        try:
            return await DromProvider().get_listing_by_url(validate_drom_url(url))
        except ProviderUnavailable as e:
            raise ProviderUnavailable(f"Ошибка Drom: {e}") from e
    url = validate_public_url(url, SUPPORTED_HOSTS)
    if host == "auto.ru":
        try:
            listing = await AutoRuProvider().get_listing_by_url(url)
            return await translate_listing(listing, settings)
        except ProviderUnavailable as e:
            raise ProviderUnavailable(f"Ошибка Auto.ru: {e}") from e
    if host in {"avito.ru", "www.avito.ru"}:
        try:
            return await AvitoProvider().get_listing_by_url(url)
        except ProviderUnavailable as e:
            raise ProviderUnavailable(f"Ошибка Авито: {e}") from e
    if host in {"encar.com", "www.encar.com", "fem.encar.com", "car.encar.com"}:
        try:
            listing = await EncarProvider().get_listing_by_url(url)
            return await translate_listing(listing, settings)
        except ProviderUnavailable as e:
            raise ProviderUnavailable(f"Ошибка Encar: {e}") from e
    if host in {"mobile.de", "www.mobile.de", "suchen.mobile.de"}:
        try:
            provider = configured_mobile_de(
                settings.mobile_api_username, settings.mobile_api_password, settings.mobile_enabled
            )
            listing = await provider.get_listing_by_url(url)
            return await translate_listing(listing, settings)
        except ProviderUnavailable as e:
            raise ProviderUnavailable(f"Ошибка mobile.de: {e}") from e
    raise ProviderUnavailable(
        "Для этой площадки не настроен разрешённый доступ. Используйте ручной ввод характеристик."
    )
