"""Recovery from redelivery and failures between source and job commits."""

import pytest
import pytest_asyncio
from app.domain.enums import RequestStatus, SearchStatus
from app.repositories.models import (
    Base,
    CarListing,
    ClientRequest,
    SearchJob,
    SearchSourceTask,
    User,
)
from app.tasks import search
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from backend.tests.helpers import FixtureProvider
from backend.tests.test_worker import MemoryRedis


@pytest_asyncio.fixture
async def worker_case(tmp_path, monkeypatch):
    database_url = f"sqlite+aiosqlite:///{tmp_path / 'recovery.sqlite'}"
    engine = create_async_engine(database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    settings = search.get_settings().model_copy(
        update={"database_url": database_url, "llm_api_key": ""}
    )
    monkeypatch.setattr(search, "get_settings", lambda: settings)
    redis = MemoryRedis()
    monkeypatch.setattr(search.Redis, "from_url", lambda *args, **kwargs: redis)
    monkeypatch.setattr(search.registry, "get_provider", lambda *args, **kwargs: FixtureProvider())
    async with factory() as session:
        owner = User(telegram_id=600, name="Manager")
        session.add(owner)
        await session.flush()
        request = ClientRequest(
            assigned_user_id=owner.id, department="AST", filters={}, status=RequestStatus.SEARCHING
        )
        session.add(request)
        await session.flush()
        job = SearchJob(request_id=request.id, filters_snapshot={})
        session.add(job)
        await session.flush()
        task = SearchSourceTask(job_id=job.id, source="fixture")
        session.add(task)
        await session.commit()
        identifiers = (task.id, job.id, request.id)
    try:
        yield factory, identifiers
    finally:
        await engine.dispose()


async def test_redelivery_repairs_job_after_source_completion(worker_case):
    factory, (task_id, job_id, request_id) = worker_case
    async with factory() as session:
        task = await session.get(SearchSourceTask, task_id)
        task.status = SearchStatus.COMPLETED
        await session.commit()
    await search.run_source(task_id)
    async with factory() as session:
        assert (await session.get(SearchJob, job_id)).status == SearchStatus.COMPLETED
        assert (await session.get(ClientRequest, request_id)).status == RequestStatus.IN_PROGRESS


async def test_permanent_http_error_is_failed_on_first_attempt(worker_case, monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from app.providers.base import ProviderRequestRejected

    factory, (task_id, job_id, _) = worker_case
    provider = SimpleNamespace(
        search_timeout_seconds=25,
        search=AsyncMock(side_effect=ProviderRequestRejected("HTTP 404", status_code=404)),
    )
    monkeypatch.setattr(search.registry, "get_provider", lambda *args, **kwargs: provider)
    with pytest.raises(ProviderRequestRejected):
        await search.run_source(task_id, final_attempt=False)
    async with factory() as session:
        task = await session.get(SearchSourceTask, task_id)
        assert task.status == SearchStatus.FAILED and task.attempts == 1
        assert (await session.get(SearchJob, job_id)).status == SearchStatus.FAILED


async def test_finalization_failure_does_not_erase_completed_source(worker_case, monkeypatch):
    factory, (task_id, job_id, _) = worker_case
    finalize = search.finalize

    async def fail(factory, job_id):
        raise OSError("lost database connection during finalization")

    monkeypatch.setattr(search, "finalize", fail)
    with pytest.raises(OSError):
        await search.run_source(task_id)
    async with factory() as session:
        assert (await session.get(SearchSourceTask, task_id)).status == SearchStatus.COMPLETED
    monkeypatch.setattr(search, "finalize", finalize)
    await search.run_source(task_id)
    async with factory() as session:
        assert (await session.get(SearchJob, job_id)).status == SearchStatus.COMPLETED


async def test_superseded_attempt_cannot_store_results(worker_case, monkeypatch):
    factory, (task_id, _, _) = worker_case

    class SupersedingProvider:
        async def search(self, filters):
            async with factory() as session:
                task = await session.get(SearchSourceTask, task_id)
                task.attempts += 1
                await session.commit()
            return await FixtureProvider().search(filters)

    monkeypatch.setattr(
        search.registry, "get_provider", lambda *args, **kwargs: SupersedingProvider()
    )
    await search.run_source(task_id)
    async with factory() as session:
        assert list(await session.scalars(select(CarListing))) == []
        assert (await session.get(SearchSourceTask, task_id)).status == SearchStatus.RUNNING


async def test_empty_snapshot_is_independent_of_later_request_edits(worker_case, monkeypatch):
    factory, (task_id, _, request_id) = worker_case
    async with factory() as session:
        request = await session.get(ClientRequest, request_id)
        request.filters = {"brand": "Audi"}
        await session.commit()
    captured = []

    class RecordingProvider:
        async def search(self, filters):
            captured.append(filters)
            return []

    monkeypatch.setattr(
        search.registry, "get_provider", lambda *args, **kwargs: RecordingProvider()
    )
    await search.run_source(task_id)
    assert len(captured) == 1
    assert captured[0].brand is None
