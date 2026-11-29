"""Convert persisted snapshots to JSON-compatible response mappings."""

from typing import Any

from app.repositories.models import Base


def serialize_entity(entity: Base) -> dict[str, Any]:
    return {column.name: getattr(entity, column.name) for column in entity.__table__.columns}
