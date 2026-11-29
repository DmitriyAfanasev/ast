"""Request storage; role-based access decisions belong to the access service."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.actors import Actor
from app.domain.enums import UserRole
from app.repositories.models import ClientRequest, CommercialProposal, PriceCalculation


class RequestRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_request(self, request_id: str, *, lock: bool = False) -> ClientRequest | None:
        query = select(ClientRequest).where(ClientRequest.id == request_id)
        if lock:
            query = query.with_for_update()
        return await self.session.scalar(query)

    async def list_requests(self, actor: Actor) -> list[ClientRequest]:
        query = select(ClientRequest).order_by(ClientRequest.created_at.desc()).limit(100)
        if actor.role == UserRole.MANAGER:
            query = query.where(ClientRequest.assigned_user_id == actor.id)
        elif actor.role == UserRole.SUPERVISOR:
            query = query.where(ClientRequest.department == actor.department)
        return list(await self.session.scalars(query))

    async def list_proposals(self, request_id: str) -> list[CommercialProposal]:
        return list(
            await self.session.scalars(
                select(CommercialProposal).where(CommercialProposal.request_id == request_id)
            )
        )

    async def list_calculations(self, request_id: str) -> list[PriceCalculation]:
        return list(
            await self.session.scalars(
                select(PriceCalculation).where(PriceCalculation.request_id == request_id)
            )
        )
