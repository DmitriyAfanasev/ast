from contextlib import asynccontextmanager

import pytest
from app.domain.schemas import CarSearchFilters
from app.providers.base import ProviderUnavailable
from app.repositories.models import (
    Base,
    CarListing,
    ClientRequest,
    RequestListing,
    SearchJob,
    SearchSourceTask,
    User,
)
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from backend.tests.helpers import FixtureProvider


class MemoryRedis:
    def __init__(self):
        self.values = {}
        self.locks = []

    async def get(self, key):
        return self.values.get(key)

    async def setex(self, key, ttl, value):
        self.values[key] = value

    @asynccontextmanager
    async def lock(self, *args, **kwargs):
        self.locks.append((args, kwargs))
        yield

    async def aclose(self):
        pass


@pytest.mark.parametrize("good_source", ["fixture", "avito"])
async def test_worker_partial_results_cache_replay_and_retry_states(
    tmp_path, monkeypatch, good_source
):
    from app.providers import registry
    from app.tasks import search

    database_url = f"sqlite+aiosqlite:///{tmp_path / 'worker.sqlite'}"
    engine = create_async_engine(database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    redis = MemoryRedis()
    monkeypatch.setattr(search.Redis, "from_url", lambda *args, **kwargs: redis)
    settings = search.get_settings().model_copy(
        update={"database_url": database_url, "enabled_providers": "fixture"}
    )
    monkeypatch.setattr(search, "get_settings", lambda: settings)
    calls = []

    class GoodProvider:
        search_timeout_seconds = 100 if good_source == "avito" else 25

        async def search(self, filters):
            calls.append(filters)
            return await FixtureProvider().search(filters)

    class BrokenProvider:
        async def search(self, filters):
            raise ProviderUnavailable("rate limited")

    monkeypatch.setattr(
        registry,
        "get_provider",
        lambda name, **kwargs: GoodProvider() if name == good_source else BrokenProvider(),
    )
    filters = CarSearchFilters(brand="BMW", model="X5", countries=["DE"], budget_rub="8000000")
    async with factory() as session:
        owner = User(telegram_id=77, name="Manager", role="manager", department="AST")
        session.add(owner)
        await session.flush()
        request = ClientRequest(
            assigned_user_id=owner.id, department="AST", filters=filters.model_dump(mode="json")
        )
        session.add(request)
        await session.flush()
        job = SearchJob(request_id=request.id, filters_snapshot=filters.model_dump(mode="json"))
        session.add(job)
        await session.flush()
        good = SearchSourceTask(job_id=job.id, source=good_source)
        bad = SearchSourceTask(job_id=job.id, source="broken")
        session.add_all([good, bad])
        await session.commit()
        good_id, bad_id, job_id, request_id = good.id, bad.id, job.id, request.id
    try:
        await search.run_source(good_id)
        with pytest.raises(ProviderUnavailable):
            await search.run_source(bad_id, final_attempt=False)
        async with factory() as session:
            assert (await session.get(SearchSourceTask, bad_id)).status == "retrying"
            assert (await session.get(SearchJob, job_id)).status == "running"
            assert await session.scalar(select(func.count()).select_from(CarListing)) == 3
        with pytest.raises(ProviderUnavailable):
            await search.run_source(bad_id, final_attempt=True)
        async with factory() as session:
            assert (await session.get(SearchJob, job_id)).status == "partial"
            assert (await session.get(SearchSourceTask, bad_id)).attempts == 2
            next_job = SearchJob(
                request_id=request_id, filters_snapshot=filters.model_dump(mode="json")
            )
            session.add(next_job)
            await session.flush()
            replay = SearchSourceTask(job_id=next_job.id, source=good_source)
            session.add(replay)
            await session.commit()
            replay_id = replay.id
        await search.run_source(good_id)  # Duplicate Celery delivery is a no-op.
        await search.run_source(replay_id)  # Equivalent search reuses Redis cache.
        assert len(calls) == 1
        provider_locks = [
            kwargs
            for args, kwargs in redis.locks
            if args[0] == f"provider-concurrency:{good_source}"
        ]
        assert provider_locks[0]["timeout"] == (110 if good_source == "avito" else 35)
        async with factory() as session:
            assert await session.scalar(select(func.count()).select_from(CarListing)) == 3
            assert await session.scalar(select(func.count()).select_from(RequestListing)) == 3
            links = list(await session.scalars(select(RequestListing)))
            assert all(any("бюджет" in reason for reason in link.reasons) for link in links)
    finally:
        await engine.dispose()
