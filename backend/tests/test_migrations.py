from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from app.core.config import get_settings
from app.repositories.models import Base
from sqlalchemy import create_engine, inspect


def test_migrations_upgrade_match_models_and_downgrade(tmp_path, monkeypatch):
    database = tmp_path / "migration.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{database}")
    get_settings.cache_clear()
    config = Config("alembic.ini")
    try:
        command.upgrade(config, "head")
        command.upgrade(config, "head")
        engine = create_engine(f"sqlite:///{database}")
        try:
            with engine.connect() as connection:
                assert compare_metadata(MigrationContext.configure(connection), Base.metadata) == []
            command.downgrade(config, "base")
            assert set(inspect(engine).get_table_names()) <= {"alembic_version"}
        finally:
            engine.dispose()
    finally:
        get_settings.cache_clear()


def test_legacy_empty_snapshot_keeps_fallback_after_upgrade(tmp_path, monkeypatch):
    import json
    import sqlite3

    database = tmp_path / "legacy.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{database}")
    get_settings.cache_clear()
    config = Config("alembic.ini")
    try:
        command.upgrade(config, "0002_search_snapshot")
        with sqlite3.connect(database) as connection:
            connection.execute(
                "INSERT INTO users (id, created_at, telegram_id, name, role, department, active) "
                "VALUES ('owner', CURRENT_TIMESTAMP, 1, 'Owner', 'manager', 'AST', 1)"
            )
            connection.execute(
                "INSERT INTO client_requests "
                "(id, created_at, assigned_user_id, department, status, filters) "
                "VALUES ('request', CURRENT_TIMESTAMP, 'owner', 'AST', 'searching', '{}')"
            )
            connection.execute(
                "INSERT INTO search_jobs (id, created_at, request_id, status, filters_snapshot) "
                "VALUES ('job', CURRENT_TIMESTAMP, 'request', 'pending', '{}')"
            )
            connection.execute(
                "INSERT INTO search_jobs (id, created_at, request_id, status, filters_snapshot) "
                "VALUES ('frozen', CURRENT_TIMESTAMP, 'request', 'pending', ?)",
                (json.dumps({"brand": "BMW"}),),
            )
        command.upgrade(config, "head")
        with sqlite3.connect(database) as connection:
            snapshots = dict(connection.execute("SELECT id, filters_snapshot FROM search_jobs"))
        assert json.loads(snapshots["job"]) is None
        assert json.loads(snapshots["frozen"]) == {"brand": "BMW"}
        command.downgrade(config, "0002_search_snapshot")
        with sqlite3.connect(database) as connection:
            snapshot = connection.execute(
                "SELECT filters_snapshot FROM search_jobs WHERE id = 'job'"
            ).fetchone()[0]
        assert json.loads(snapshot) == {}
    finally:
        get_settings.cache_clear()
