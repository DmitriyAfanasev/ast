from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from http import HTTPStatus
from typing import Any
from urllib.parse import quote, urlparse

import httpx
from aiogram.types import Message

from .contracts import ConfigurationError, JsonObject

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Settings:
    bot_token: str
    api_key: str
    backend_url: str
    redis_url: str

    @classmethod
    def from_env(cls) -> Settings:
        names = ("BOT_TOKEN", "API_KEY", "BACKEND_URL", "REDIS_URL")
        values = [os.environ.get(name, "").strip() for name in names]
        missing = [name for name, value in zip(names, values) if not value]
        if missing:
            raise ConfigurationError("Missing environment variables: " + ", ".join(missing))
        if urlparse(values[2]).scheme not in {"http", "https"}:
            raise ConfigurationError("BACKEND_URL must use http or https")
        if urlparse(values[3]).scheme not in {"redis", "rediss"}:
            raise ConfigurationError("REDIS_URL must use redis or rediss")
        return cls(*values)


class APIError(Exception):
    """A safe, user-facing backend error (response bodies may contain secrets)."""


class BackendConfigurationError(APIError):
    """The backend does not expose a required authentication endpoint."""


def path(*parts: object) -> str:
    return "/".join(quote(str(part), safe="") for part in parts)


def items(data: object) -> list[JsonObject]:
    if isinstance(data, list):
        return [row for row in data if isinstance(row, dict)]
    if isinstance(data, dict):
        for key in ("items", "results", "requests", "listings", "users"):
            if isinstance(data.get(key), list):
                return items(data[key])
    raise APIError("Сервер вернул неизвестный формат списка.")


def identifier(data: object) -> str:
    if not isinstance(data, dict) or data.get("id") is None:
        raise APIError("Сервер не вернул идентификатор.")
    return str(data["id"])


class Backend:
    def __init__(
        self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        api_base_url = settings.backend_url.rstrip("/")
        if not api_base_url.endswith("/api/v1"):
            api_base_url += "/api/v1"
        self.client = httpx.AsyncClient(
            base_url=api_base_url + "/",
            headers={"X-API-Key": settings.api_key},
            timeout=httpx.Timeout(60, connect=10),
            transport=transport,
            follow_redirects=False,
            trust_env=False,
        )

    async def close(self) -> None:
        await self.client.aclose()

    async def call(
        self, user: int, method: str, endpoint: str, *, pdf: bool = False, **kwargs: Any
    ) -> Any:
        try:
            response = await self.client.request(
                method, endpoint.lstrip("/"), headers={"X-Telegram-ID": str(user)}, **kwargs
            )
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            if (
                status == HTTPStatus.NOT_FOUND
                and exc.request.method == "GET"
                and endpoint.strip("/") == "me"
            ):
                log.error(
                    "Backend profile endpoint returned 404; check BACKEND_URL "
                    "and deploy matching backend and bot versions"
                )
                raise BackendConfigurationError(
                    "Сервис проверки доступа недоступен. Обратитесь к администратору."
                ) from exc
            messages = {
                401: "Ошибка API-ключа сервера.",
                403: "Нет доступа. Проверьте регистрацию сотрудника и его роль.",
                404: "Объект не найден.",
                409: "Действие недоступно в текущем состоянии. Обновите данные.",
                422: "Сервер отклонил данные. Проверьте значения полей.",
                429: "Сервер занят. Повторите позже.",
            }
            raise APIError(messages.get(status, f"Ошибка сервера (HTTP {status}).")) from exc
        except httpx.RequestError as exc:
            raise APIError(
                "Сервер недоступен. Перед повторной отправкой проверьте историю."
            ) from exc
        if pdf:
            if not response.content.startswith(b"%PDF-"):
                raise APIError("Сервер не вернул PDF.")
            if len(response.content) > 49 * 1024 * 1024:
                raise APIError("PDF слишком большой для отправки в Telegram.")
            return response.content
        if response.status_code == 204 or not response.content:
            return {}
        try:
            return response.json()
        except ValueError as exc:
            raise APIError("Сервер вернул некорректный ответ.") from exc


def get_sender_id(message: Message) -> int:
    """Reject service messages before attempting an employee API call."""
    if message.from_user is None:
        raise APIError("Не удалось определить отправителя сообщения.")
    return message.from_user.id
