"""Authenticated actor passed to application services without HTTP dependencies."""

from dataclasses import dataclass

from app.domain.enums import UserRole


@dataclass(frozen=True)
class Actor:
    id: str
    role: UserRole
    department: str
