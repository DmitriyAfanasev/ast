"""Infrastructure contracts consumed by application services."""

from typing import Protocol


class SearchPublisher(Protocol):
    async def publish_search(self, task_id: str) -> None: ...
