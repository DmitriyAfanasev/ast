"""Search job and source-task queries, including batch updates for retries."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import SearchStatus
from app.repositories.models import SearchJob, SearchSourceTask


class SearchRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def find_active_job(self, request_id: str) -> SearchJob | None:
        return await self.session.scalar(
            select(SearchJob).where(
                SearchJob.request_id == request_id,
                SearchJob.status.in_([SearchStatus.PENDING, SearchStatus.RUNNING]),
            )
        )

    async def list_jobs(self, request_id: str) -> list[SearchJob]:
        return list(
            await self.session.scalars(
                select(SearchJob)
                .where(SearchJob.request_id == request_id)
                .order_by(SearchJob.created_at.desc())
            )
        )

    async def list_tasks(
        self, request_id: str, *, failed_only: bool = False
    ) -> list[SearchSourceTask]:
        query = select(SearchSourceTask).join(SearchJob).where(SearchJob.request_id == request_id)
        if failed_only:
            query = query.where(SearchSourceTask.status == SearchStatus.FAILED)
        return list(await self.session.scalars(query))
