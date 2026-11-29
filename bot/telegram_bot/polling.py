from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import Bot

from .api import APIError, Backend, path
from .contracts import SearchStatus

log = logging.getLogger(__name__)
SUCCESS = {SearchStatus.COMPLETED, SearchStatus.PARTIAL}
FAILED = {SearchStatus.FAILED}


def search_status(data: dict[str, Any]) -> str:
    # /requests/{id} returns jobs newest first; request status stays searching.
    jobs = data.get("jobs")
    if isinstance(jobs, list) and jobs:
        return str(jobs[0].get("status", "unknown")).lower()
    nested = data.get("search")
    value = data.get("search_status")
    if value is None and isinstance(nested, dict):
        value = nested.get("status")
    return str(value if value is not None else "unknown").lower()


class SearchPoller:
    def __init__(
        self,
        api: Backend,
        bot: Bot,
        interval: float = 3,
        attempts: int = 100,
        on_results: Callable[[int, int, str], Awaitable[None]] | None = None,
    ) -> None:
        self.api, self.bot = api, bot
        self.interval, self.attempts = interval, attempts
        self.on_results = on_results
        self.tasks: dict[tuple[int, str], asyncio.Task[None]] = {}

    def start(self, user: int, chat: int, request: str) -> bool:
        key = (user, request)
        if key in self.tasks:
            return False
        task = asyncio.create_task(self.poll_results(user, chat, request))
        self.tasks[key] = task
        task.add_done_callback(lambda _: self.tasks.pop(key, None))
        return True

    async def poll_results(self, user: int, chat: int, request: str) -> None:
        try:
            for _ in range(self.attempts):
                await asyncio.sleep(self.interval)
                data = await self.api.call(user, "GET", path("requests", request))
                status = search_status(data)
                if status in SUCCESS | FAILED:
                    text = (
                        "Поиск завершён."
                        if status in SUCCESS
                        else "Поиск завершился с ошибкой. Повторите сбои источников из заявки."
                    )
                    if status == SearchStatus.PARTIAL:
                        text = (
                            "Поиск завершён частично. Есть сбои источников; "
                            "их можно повторить из заявки."
                        )
                    await self.bot.send_message(chat, f"Заявка {request}\n{text}")
                    if self.on_results:
                        await self.on_results(user, chat, request)
                    return
            await self.bot.send_message(
                chat,
                f"Заявка {request}: ожидание поиска завершено. "
                "Проверьте /history и нажмите «Следить за поиском».",
            )
        except APIError as exc:
            await self.bot.send_message(
                chat, f"Наблюдение за поиском остановлено: {exc}\nВозобновить можно через /history."
            )
        except Exception:
            log.exception("Search monitor failed")
            try:
                await self.bot.send_message(
                    chat, "Не удалось показать результаты поиска. Откройте /history."
                )
            except Exception:
                log.warning("Could not notify search user")

    async def close(self) -> None:
        tasks = list(self.tasks.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
