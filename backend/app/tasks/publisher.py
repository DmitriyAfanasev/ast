"""Queue boundary: application services await publishing without blocking the event loop."""

import asyncio

from app.tasks.search import search_source


class CelerySearchPublisher:
    async def publish_search(self, task_id: str) -> None:
        await asyncio.to_thread(search_source.delay, task_id)
