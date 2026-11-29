import asyncio
import hashlib
import json
from datetime import UTC, datetime, timedelta

import structlog
from celery import Task
from redis.asyncio import Redis
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.domain.enums import RequestStatus, SearchStatus
from app.domain.errors import EntityNotFound
from app.domain.schemas import CarListing, CarSearchFilters
from app.llm.translation import translate_listing
from app.providers import registry
from app.providers.base import (
    ProviderAccessRestricted,
    ProviderRequestRejected,
    ProviderUnavailable,
)
from app.repositories.models import ClientRequest, SearchJob, SearchSourceTask
from app.services.listings import store_listing
from app.services.matching import match_reasons
from app.tasks.celery_app import celery_app

log = structlog.get_logger()


async def run_source(task_id: str, final_attempt: bool = True) -> None:
    # A new engine per Celery invocation avoids sharing asyncpg connections across event loops.

    settings = get_settings()
    engine = create_async_engine(settings.database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    redis = Redis.from_url(settings.redis_url, decode_responses=True)
    attempt_number: int | None = None
    try:
        async with factory() as session:
            task = await session.scalar(
                select(SearchSourceTask).where(SearchSourceTask.id == task_id).with_for_update()
            )
            if task is None:
                return
            if task.status == SearchStatus.COMPLETED:
                # Redelivery must repair a crash between the source and job commits.
                await session.commit()
                await finalize(factory, task.job_id)
                return
            current = datetime.now(UTC)
            lease = task.lease_until
            if (
                lease
                and lease.replace(tzinfo=UTC) > current
                and task.status == SearchStatus.RUNNING
            ):
                return
            task.status = SearchStatus.RUNNING
            task.attempts += 1
            attempt_number = task.attempts
            task.lease_until = current + timedelta(seconds=300)
            job = await session.get(SearchJob, task.job_id)
            if job is None:
                raise EntityNotFound("Search job no longer exists")
            request = await session.get(ClientRequest, job.request_id)
            if request is None:
                raise EntityNotFound("Customer request no longer exists")
            filters = CarSearchFilters.model_validate(
                request.filters if job.filters_snapshot is None else job.filters_snapshot
            )
            source = task.source
            request_id = request.id
            await session.commit()
        canonical = filters.model_dump(mode="json")
        if isinstance(canonical.get("countries"), list):
            canonical["countries"] = sorted(canonical["countries"])
        digest = hashlib.sha256(json.dumps(canonical, sort_keys=True).encode()).hexdigest()
        cache_source = source
        if (
            source in {"mobile_de", "mobile.de"}
            and settings.mobile_enabled
            and settings.mobile_api_username
            and settings.mobile_api_password
        ):
            cache_source = "mobile_de:api"
        cache_key = f"search:v5:{cache_source}:{digest}"
        provider = registry.get_provider(
            source,
            mobile_api_username=settings.mobile_api_username,
            mobile_api_password=settings.mobile_api_password,
            mobile_enabled=settings.mobile_enabled,
        )
        source_timeout = getattr(provider, "search_timeout_seconds", 25)
        cached = await redis.get(cache_key)
        if cached:
            results = json.loads(cached)
        else:
            # The distributed lock also deduplicates concurrent equivalent requests.
            async with redis.lock(
                f"lock:{cache_key}", timeout=source_timeout + 90, blocking_timeout=35
            ):
                cached = await redis.get(cache_key)
                if cached:
                    results = json.loads(cached)
                else:
                    async with redis.lock(
                        f"provider-concurrency:{source}",
                        timeout=source_timeout + 10,
                        blocking_timeout=30,
                    ):
                        listings = await asyncio.wait_for(
                            provider.search(filters), timeout=source_timeout
                        )
                    if settings.llm_api_key:
                        semaphore = asyncio.Semaphore(3)

                        async def translate(item: CarListing) -> CarListing:
                            async with semaphore:
                                try:
                                    return await asyncio.wait_for(
                                        translate_listing(item, settings), 22
                                    )
                                except TimeoutError:
                                    return item

                        try:
                            listings = await asyncio.wait_for(
                                asyncio.gather(*(translate(item) for item in listings)), timeout=35
                            )
                        except TimeoutError:
                            pass  # Original descriptions stay available; translation is optional.
                    results = [item.model_dump(mode="json") for item in listings]
                    await redis.setex(cache_key, settings.search_cache_ttl, json.dumps(results))
        async with factory() as session:
            task = await session.scalar(
                select(SearchSourceTask).where(SearchSourceTask.id == task_id).with_for_update()
            )
            if task is None or task.status == SearchStatus.COMPLETED:
                return
            if task.attempts != attempt_number:
                # A later delivery owns the lease; this attempt cannot write its results.
                return
            # Serialize listing upserts across sources/jobs with a database advisory lock.
            if engine.dialect.name == "postgresql":
                await session.execute(text("SELECT pg_advisory_xact_lock(7654321)"))
            for data in results:
                await store_listing(session, request_id, data, match_reasons(data, canonical))
            task.status = SearchStatus.COMPLETED
            task.error = None
            task.lease_until = None
            await session.commit()
        await finalize(factory, task.job_id)
    except Exception as exc:
        async with factory() as session:
            task = await session.scalar(
                select(SearchSourceTask).where(SearchSourceTask.id == task_id).with_for_update()
            )
            if (
                task is not None
                and task.status != SearchStatus.COMPLETED
                and attempt_number is not None
                and task.attempts == attempt_number
            ):
                task.status = (
                    SearchStatus.FAILED
                    if final_attempt
                    or isinstance(exc, (ProviderAccessRestricted, ProviderRequestRejected))
                    else SearchStatus.RETRYING
                )
                task.error = (
                    str(exc)[:450]
                    if isinstance(exc, ProviderUnavailable)
                    else f"Источник недоступен ({type(exc).__name__}); можно повторить поиск"
                )
                task.lease_until = None
                await session.commit()
                await finalize(factory, task.job_id)
        log.warning("source_failed", task_id=task_id, error_type=type(exc).__name__)
        raise
    finally:
        try:
            await redis.aclose()
        finally:
            await engine.dispose()


async def finalize(factory: async_sessionmaker[AsyncSession], job_id: str) -> None:
    async with factory() as session:
        job = await session.scalar(
            select(SearchJob).where(SearchJob.id == job_id).with_for_update()
        )
        if job is None:
            return
        tasks = list(
            (
                await session.scalars(
                    select(SearchSourceTask).where(SearchSourceTask.job_id == job_id)
                )
            ).all()
        )
        statuses = [item.status for item in tasks]
        if statuses and all(
            status in {SearchStatus.COMPLETED, SearchStatus.FAILED} for status in statuses
        ):
            job.status = (
                SearchStatus.COMPLETED
                if all(s == SearchStatus.COMPLETED for s in statuses)
                else SearchStatus.PARTIAL
                if SearchStatus.COMPLETED in statuses
                else SearchStatus.FAILED
            )
        else:
            job.status = SearchStatus.RUNNING
        if job.status in {SearchStatus.COMPLETED, SearchStatus.PARTIAL, SearchStatus.FAILED}:
            request = await session.get(ClientRequest, job.request_id)
            if request is not None and request.status == RequestStatus.SEARCHING:
                request.status = RequestStatus.IN_PROGRESS
        await session.commit()


@celery_app.task(bind=True, max_retries=3, name="ast.search_source")
def search_source(self: Task, task_id: str) -> None:
    try:
        asyncio.run(run_source(task_id, final_attempt=self.request.retries >= self.max_retries))
    except (ProviderAccessRestricted, ProviderRequestRejected):
        raise
    except Exception as exc:
        raise self.retry(exc=exc, countdown=min(120, 2 ** (self.request.retries + 2)))
