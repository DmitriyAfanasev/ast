"""Create idempotent searches and retry failed sources using a queue port."""

from typing import Any

from app.core.config import Settings
from app.domain.actors import Actor
from app.domain.enums import RequestStatus, SearchStatus
from app.domain.errors import InvalidInput, QueueUnavailable
from app.domain.ports import SearchPublisher
from app.repositories.models import SearchJob, SearchSourceTask
from app.repositories.searches import SearchRepository
from app.services.access import AccessService
from app.services.audit import record_audit
from app.services.serialization import serialize_entity


class SearchService:
    def __init__(
        self,
        repository: SearchRepository,
        access: AccessService,
        publisher: SearchPublisher,
        settings: Settings,
    ) -> None:
        self.repository = repository
        self.access = access
        self.publisher = publisher
        self.settings = settings

    async def start_search(self, request_id: str, actor: Actor) -> dict[str, Any]:
        request = await self.access.get_accessible_request(request_id, actor, lock=True)
        active = await self.repository.find_active_job(request_id)
        if active is not None:
            return serialize_entity(active)
        sources = list(
            dict.fromkeys(
                source.strip()
                for source in self.settings.enabled_providers.split(",")
                if source.strip()
            )
        )
        if not sources:
            raise InvalidInput("Не включен ни один источник")
        session = self.repository.session
        job = SearchJob(request_id=request_id, filters_snapshot=request.filters)
        session.add(job)
        await session.flush()
        tasks = [SearchSourceTask(job_id=job.id, source=source) for source in sources]
        session.add_all(tasks)
        request.status = RequestStatus.SEARCHING
        record_audit(session, actor, "search.created", job.id)
        await session.commit()
        await self.publish_tasks(tasks, [job])
        return serialize_entity(job)

    async def retry_search(self, request_id: str, actor: Actor) -> dict[str, int]:
        request = await self.access.get_accessible_request(request_id, actor, lock=True)
        tasks = await self.repository.list_tasks(request_id, failed_only=True)
        job_ids = {task.job_id for task in tasks}
        jobs = [job for job in await self.repository.list_jobs(request_id) if job.id in job_ids]
        for task in tasks:
            task.status = SearchStatus.PENDING
            task.error = None
            task.lease_until = None
        for job in jobs:
            job.status = SearchStatus.RUNNING
        if tasks:
            request.status = RequestStatus.SEARCHING
            record_audit(self.repository.session, actor, "search.retried", request_id)
        await self.repository.session.commit()
        await self.publish_tasks(tasks, jobs)
        return {"retried": len(tasks)}

    async def publish_tasks(self, tasks: list[SearchSourceTask], jobs: list[SearchJob]) -> None:
        """Preserve accepted tasks; mark only unsent tasks failed after broker errors.

        A process crash between commit and publish still requires a transactional
        outbox. This recovery handles broker exceptions, not exactly-once delivery.
        """
        for position, task in enumerate(tasks):
            try:
                await self.publisher.publish_search(task.id)
            except Exception as error:
                # Queue implementations have unrelated exception hierarchies. Convert them
                # at this infrastructure boundary and keep credentials out of responses.
                for unsent in tasks[position:]:
                    unsent.status = SearchStatus.FAILED
                    unsent.error = "Очередь недоступна; повторите задачу"
                request_ids = {job.request_id for job in jobs}
                all_tasks = [
                    source_task
                    for request_id in request_ids
                    for source_task in await self.repository.list_tasks(request_id)
                ]
                for job in jobs:
                    statuses = [
                        source_task.status
                        for source_task in all_tasks
                        if source_task.job_id == job.id
                    ]
                    job.status = summarize_search_status(statuses)
                await self.repository.session.commit()
                raise QueueUnavailable("Очередь временно недоступна") from error


def summarize_search_status(statuses: list[SearchStatus]) -> SearchStatus:
    if not statuses:
        return SearchStatus.FAILED
    if any(value not in {SearchStatus.COMPLETED, SearchStatus.FAILED} for value in statuses):
        return SearchStatus.RUNNING
    if all(value == SearchStatus.COMPLETED for value in statuses):
        return SearchStatus.COMPLETED
    if SearchStatus.COMPLETED in statuses:
        return SearchStatus.PARTIAL
    return SearchStatus.FAILED
