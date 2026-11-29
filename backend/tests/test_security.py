import pytest
from app.core.config import get_settings
from app.domain.errors import AccessDenied, AuthenticationFailed, EntityNotFound
from app.repositories.models import ClientRequest, User
from app.repositories.requests import RequestRepository
from app.repositories.users import UserRepository
from app.services.access import AccessService, AuthenticationService


@pytest.mark.parametrize(
    "role,department,allowed",
    [
        ("admin", "Other", True),
        ("manager", "AST", False),
        ("supervisor", "AST", True),
        ("supervisor", "Other", False),
    ],
)
async def test_request_access_is_scoped(session, role, department, allowed):
    owner = User(telegram_id=1, name="Owner", department="AST")
    actor = User(telegram_id=2, name="Actor", role=role, department=department)
    session.add_all([owner, actor])
    await session.flush()
    request = ClientRequest(assigned_user_id=owner.id, department="AST", filters={})
    session.add(request)
    await session.flush()
    assert (
        await AccessService(RequestRepository(session)).get_accessible_request(request.id, owner)
        is request
    )
    if allowed:
        assert (
            await AccessService(RequestRepository(session)).get_accessible_request(
                request.id, actor
            )
            is request
        )
    else:
        with pytest.raises(AccessDenied):
            await AccessService(RequestRepository(session)).get_accessible_request(
                request.id, actor
            )


async def test_missing_request_returns_404(session):
    actor = User(telegram_id=1, name="Owner", role="admin")
    with pytest.raises(EntityNotFound):
        await AccessService(RequestRepository(session)).get_accessible_request("missing", actor)


async def test_auth_requires_key_and_active_known_user(session, monkeypatch):
    monkeypatch.setenv("API_KEY", "a-test-key-with-at-least-24-chars")
    get_settings.cache_clear()
    try:
        user = User(telegram_id=42, name="Test", active=True)
        session.add(user)
        await session.flush()
        assert (
            await AuthenticationService(UserRepository(session), get_settings()).authenticate(
                "a-test-key-with-at-least-24-chars", 42
            )
            is user
        )
        for key, telegram_id, status in [
            ("wrong", 42, 401),
            ("", 42, 401),
            ("a-test-key-with-at-least-24-chars", 43, 403),
        ]:
            with pytest.raises(AuthenticationFailed if status == 401 else AccessDenied):
                await AuthenticationService(UserRepository(session), get_settings()).authenticate(
                    key, telegram_id
                )
        user.active = False
        with pytest.raises(AccessDenied):
            await AuthenticationService(UserRepository(session), get_settings()).authenticate(
                "a-test-key-with-at-least-24-chars", 42
            )
    finally:
        get_settings.cache_clear()
