"""Regression contracts for application composition and persistence boundaries."""

import ast
from pathlib import Path

from app.repositories.models import AuditEvent, SearchJob, SearchSourceTask
from sqlalchemy import select


def test_api_modules_only_delegate_to_application_services():
    for path in (Path(__file__).parents[1] / "app" / "api").rglob("*.py"):
        module = ast.parse(path.read_text())
        for node in ast.walk(module):
            if isinstance(node, ast.ImportFrom):
                assert node.module not in {"sqlalchemy", "app.repositories.models"}, path
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                assert not any(
                    isinstance(child, (ast.Import, ast.ImportFrom)) for child in ast.walk(node)
                ), path


def test_create_app_builds_independent_applications():
    from app.main import create_app

    first = create_app()
    second = create_app()
    assert first is not second
    assert first.state.dishka_container is not second.state.dishka_container
    assert "/api/v1/requests" in first.openapi()["paths"]
    assert first.openapi()["paths"]["/api/v1/requests/{request_id}/listings"]["get"]


async def test_admin_can_delegate_admin_role_with_audit(client, session):
    users = (await client.get("/api/v1/users", headers={"X-Telegram-ID": "101"})).json()
    manager = next(user for user in users if user["telegram_id"] == 102)
    response = await client.patch(
        f"/api/v1/users/{manager['id']}", json={"role": "admin"}, headers={"X-Telegram-ID": "101"}
    )
    assert response.status_code == 200
    assert (await client.get("/api/v1/me")).json()["role"] == "admin"
    assert (
        await client.post("/api/v1/users", json={"telegram_id": 105, "name": "Employee"})
    ).status_code == 201
    event = await session.scalar(select(AuditEvent).where(AuditEvent.target_id == manager["id"]))
    assert event.action == "user.updated"


async def test_admin_cannot_remove_own_admin_access(client):
    admin = (await client.get("/api/v1/me", headers={"X-Telegram-ID": "101"})).json()
    for change in ({"role": "manager"}, {"active": False}):
        response = await client.patch(
            f"/api/v1/users/{admin['id']}", json=change, headers={"X-Telegram-ID": "101"}
        )
        assert response.status_code == 409


async def test_retry_broker_failure_marks_unsent_tasks_retryable(client, session, monkeypatch):
    from app.tasks.search import search_source

    request_id = (await client.post("/api/v1/requests", json={"filters": {}})).json()["id"]
    job = SearchJob(request_id=request_id, status="failed")
    session.add(job)
    await session.flush()
    source_task = SearchSourceTask(job_id=job.id, source="fixture", status="failed")
    session.add(source_task)
    await session.commit()

    def fail(task_id):
        raise ConnectionError("broker down")

    monkeypatch.setattr(search_source, "delay", fail)
    response = await client.post(f"/api/v1/requests/{request_id}/retry")
    assert response.status_code == 503
    await session.refresh(source_task)
    await session.refresh(job)
    assert source_task.status == "failed"
    assert job.status == "failed"


async def test_partial_publish_failure_preserves_accepted_task(client, session, monkeypatch):
    from app.tasks.search import search_source

    request_id = (await client.post("/api/v1/requests", json={"filters": {}})).json()["id"]
    job = SearchJob(request_id=request_id, status="failed")
    session.add(job)
    await session.flush()
    first = SearchSourceTask(job_id=job.id, source="first", status="failed")
    second = SearchSourceTask(job_id=job.id, source="second", status="failed")
    session.add_all([first, second])
    await session.commit()
    accepted = []

    def publish(task_id):
        if accepted:
            raise ConnectionError("broker down")
        accepted.append(task_id)

    monkeypatch.setattr(search_source, "delay", publish)
    response = await client.post(f"/api/v1/requests/{request_id}/retry")
    assert response.status_code == 503
    await session.refresh(first)
    await session.refresh(second)
    await session.refresh(job)
    assert accepted == [first.id]
    assert first.status == "pending"
    assert second.status == "failed"
    assert job.status == "running"


async def test_individual_calculation_does_not_accept_legal_or_leasing_scenarios(client, session):
    from app.repositories.models import PriceCalculation
    from sqlalchemy import func

    request_id = (await client.post("/api/v1/requests", json={"filters": {}})).json()["id"]
    listing = (
        await client.post(
            f"/api/v1/requests/{request_id}/manual",
            json={
                "listing": {
                    "source": "manual",
                    "external_id": "original",
                    "brand": "BMW",
                    "model": "X5",
                    "price": "30000",
                    "currency": "EUR",
                    "country": "DE",
                }
            },
        )
    ).json()
    endpoint = f"/api/v1/requests/{request_id}/listings/{listing['id']}/calculate"
    for scenario in ({"buyer_type": "legal_entity"}, {"purchase_purpose": "leasing"}):
        rejected = await client.post(endpoint, json=scenario)
        assert rejected.status_code == 422
        assert "лизинга" in rejected.json()["detail"]
    assert await session.scalar(select(func.count()).select_from(PriceCalculation)) == 0
    calculation = await client.post(endpoint, json={"mode": "detailed"})
    assert calculation.status_code == 201
    assert calculation.json()["assumptions"]["buyer_type"] == "individual"
    assert calculation.json()["assumptions"]["purchase_purpose"] == "personal"


async def test_existing_string_roles_are_loaded_as_enums(client, session):
    from app.domain.enums import UserRole
    from app.repositories.models import User
    from sqlalchemy import text

    user_id = (await client.get("/api/v1/me")).json()["id"]
    await session.execute(
        text("UPDATE users SET role = 'supervisor' WHERE id = :id"), {"id": user_id}
    )
    await session.commit()
    employee = await session.scalar(
        select(User).where(User.id == user_id).execution_options(populate_existing=True)
    )
    assert employee.role is UserRole.SUPERVISOR
