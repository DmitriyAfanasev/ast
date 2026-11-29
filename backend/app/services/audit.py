"""Audit entries are committed in the same transaction as the business mutation."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.actors import Actor
from app.repositories.models import AuditEvent


def record_audit(session: AsyncSession, actor: Actor, action: str, target_id: str) -> None:
    session.add(AuditEvent(actor_id=actor.id, action=action, target_id=target_id))
