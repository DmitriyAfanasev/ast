"""Wire values owned by the standalone bot; kept compatible with the backend API."""

from enum import StrEnum
from typing import Any

JsonObject = dict[str, Any]
KeyboardRows = list[list[tuple[str, JsonObject]]]


class UserRole(StrEnum):
    MANAGER = "manager"
    SUPERVISOR = "supervisor"
    ADMIN = "admin"


class SearchStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    RETRYING = "retrying"
    COMPLETED = "completed"
    PARTIAL = "partial"
    FAILED = "failed"


class FormValidationError(ValueError):
    """A user supplied a value that cannot be accepted by a bot form."""


class ConfigurationError(ValueError):
    """Required bot runtime settings are absent or invalid."""


PAGE_SIZE = 5

SORTS = (
    ("Сначала свежие", "newest"),
    ("По бюджету", "budget"),
    ("По году", "year"),
    ("По пробегу", "mileage"),
    ("По пожеланиям", "preferences"),
)

STATUSES = (
    ("Новая", "new"),
    ("В работе", "in_progress"),
    ("КП отправлено", "proposal_sent"),
    ("Завершена", "completed"),
    ("Отменена", "cancelled"),
)

LANGUAGES = (("Русский", "ru"), ("English", "en"), ("Deutsch", "de"), ("한국어", "ko"))
