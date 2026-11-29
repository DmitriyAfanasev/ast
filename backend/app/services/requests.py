"""Customer request lifecycle and assignment rules."""

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.actors import Actor
from app.domain.commands import CreateRequest, UpdateRequest
from app.domain.enums import UserRole
from app.domain.errors import AccessDenied, InvalidInput
from app.domain.schemas import CarSearchFilters
from app.repositories.models import ClientRequest
from app.repositories.requests import RequestRepository
from app.repositories.searches import SearchRepository
from app.repositories.users import UserRepository
from app.services.access import AccessService
from app.services.audit import record_audit
from app.services.serialization import serialize_entity


async def add_request(
    session: AsyncSession, filters: CarSearchFilters, actor: Actor
) -> ClientRequest:
    request = ClientRequest(
        assigned_user_id=actor.id,
        department=actor.department,
        filters=filters.model_dump(mode="json"),
    )
    session.add(request)
    await session.flush()
    record_audit(session, actor, "request.created", request.id)
    return request


class RequestService:
    def __init__(
        self,
        repository: RequestRepository,
        users: UserRepository,
        searches: SearchRepository,
        access: AccessService,
    ) -> None:
        self.repository = repository
        self.users = users
        self.searches = searches
        self.access = access

    async def create_request(self, body: CreateRequest, actor: Actor) -> dict[str, Any]:
        session = self.repository.session
        request = await add_request(session, body.filters, actor)
        await session.commit()
        return serialize_entity(request)

    async def list_requests(self, actor: Actor) -> list[dict[str, Any]]:
        return [serialize_entity(request) for request in await self.repository.list_requests(actor)]

    async def get_request(self, request_id: str, actor: Actor) -> dict[str, Any]:
        request = await self.access.get_accessible_request(request_id, actor)
        return {
            **serialize_entity(request),
            "jobs": [serialize_entity(job) for job in await self.searches.list_jobs(request_id)],
            "source_tasks": [
                serialize_entity(task) for task in await self.searches.list_tasks(request_id)
            ],
            "proposals": [
                serialize_entity(proposal)
                for proposal in await self.repository.list_proposals(request_id)
            ],
            "calculations": [
                serialize_entity(calculation)
                for calculation in await self.repository.list_calculations(request_id)
            ],
        }

    async def update_request(
        self,
        request_id: str,
        body: UpdateRequest,
        actor: Actor,
    ) -> dict[str, Any]:
        request = await self.access.get_accessible_request(request_id, actor, lock=True)
        if body.assigned_user_id:
            await self.assign_request(request, body.assigned_user_id, actor)
        if body.filters is not None:
            request.filters = body.filters.model_dump(mode="json")
        if body.status is not None:
            request.status = body.status
        session = self.repository.session
        record_audit(session, actor, "request.updated", request.id)
        await session.commit()
        return serialize_entity(request)

    async def assign_request(self, request: ClientRequest, user_id: str, actor: Actor) -> None:
        if actor.role not in {UserRole.ADMIN, UserRole.SUPERVISOR}:
            raise AccessDenied("Переназначение доступно руководителю")
        assignee = await self.users.get_user(user_id)
        if (
            assignee is None
            or not assignee.active
            or (actor.role == UserRole.SUPERVISOR and assignee.department != actor.department)
        ):
            raise InvalidInput("Недоступный ответственный сотрудник")
        request.assigned_user_id = assignee.id
        request.department = assignee.department
