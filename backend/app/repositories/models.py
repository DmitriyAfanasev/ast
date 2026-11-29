"""Persisted records. Enum values retain the existing VARCHAR wire format."""

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy import (
    Enum as SQLAlchemyEnum,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.domain.enums import RequestStatus, SearchStatus, UserRole, VerificationStatus


class Base(DeclarativeBase):
    pass


class Identity:
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )


class User(Identity, Base):
    __tablename__ = "users"
    telegram_id: Mapped[int] = mapped_column(BigInteger, unique=True)
    name: Mapped[str] = mapped_column(String(200))
    role: Mapped[UserRole] = mapped_column(
        SQLAlchemyEnum(
            UserRole,
            native_enum=False,
            create_constraint=False,
            values_callable=lambda values: [value.value for value in values],
            validate_strings=True,
            length=20,
        ),
        default=UserRole.MANAGER,
    )
    department: Mapped[str] = mapped_column(String(100), default="AST")
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class ClientRequest(Identity, Base):
    __tablename__ = "client_requests"
    assigned_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    department: Mapped[str] = mapped_column(String(100))
    status: Mapped[RequestStatus] = mapped_column(
        SQLAlchemyEnum(
            RequestStatus,
            native_enum=False,
            create_constraint=False,
            values_callable=lambda values: [value.value for value in values],
            validate_strings=True,
            length=30,
        ),
        default=RequestStatus.NEW,
    )
    filters: Mapped[dict[str, Any]] = mapped_column(JSON)


class SearchJob(Identity, Base):
    __tablename__ = "search_jobs"
    request_id: Mapped[str] = mapped_column(ForeignKey("client_requests.id"))
    filters_snapshot: Mapped[dict[str, Any] | None] = mapped_column(
        JSON, default=dict, nullable=False
    )
    status: Mapped[SearchStatus] = mapped_column(
        SQLAlchemyEnum(
            SearchStatus,
            native_enum=False,
            create_constraint=False,
            values_callable=lambda values: [value.value for value in values],
            validate_strings=True,
            length=30,
        ),
        default=SearchStatus.PENDING,
    )


class SearchSourceTask(Identity, Base):
    __tablename__ = "search_source_tasks"
    __table_args__ = (UniqueConstraint("job_id", "source"),)
    job_id: Mapped[str] = mapped_column(ForeignKey("search_jobs.id"))
    source: Mapped[str] = mapped_column(String(50))
    status: Mapped[SearchStatus] = mapped_column(
        SQLAlchemyEnum(
            SearchStatus,
            native_enum=False,
            create_constraint=False,
            values_callable=lambda values: [value.value for value in values],
            validate_strings=True,
            length=30,
        ),
        default=SearchStatus.PENDING,
    )
    error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class CarListing(Identity, Base):
    __tablename__ = "car_listings"
    __table_args__ = (UniqueConstraint("source", "external_id"),)
    source: Mapped[str] = mapped_column(String(50))
    external_id: Mapped[str] = mapped_column(String(200))
    data: Mapped[dict[str, Any]] = mapped_column(JSON)


class RequestListing(Identity, Base):
    __tablename__ = "request_listings"
    __table_args__ = (UniqueConstraint("request_id", "listing_id"),)
    request_id: Mapped[str] = mapped_column(ForeignKey("client_requests.id"))
    listing_id: Mapped[str] = mapped_column(ForeignKey("car_listings.id"))
    favorite: Mapped[bool] = mapped_column(Boolean, default=False)
    reasons: Mapped[list[str]] = mapped_column(JSON, default=list)


class CarVerification(Identity, Base):
    __tablename__ = "car_verifications"
    listing_id: Mapped[str] = mapped_column(ForeignKey("car_listings.id"))
    field: Mapped[str] = mapped_column(String(100))
    source: Mapped[str] = mapped_column(String(500))
    status: Mapped[VerificationStatus] = mapped_column(
        SQLAlchemyEnum(
            VerificationStatus,
            native_enum=False,
            create_constraint=False,
            values_callable=lambda values: [value.value for value in values],
            validate_strings=True,
            length=40,
        ),
        default=VerificationStatus.UNVERIFIED,
    )


class PriceCalculation(Identity, Base):
    __tablename__ = "price_calculations"
    __table_args__ = (UniqueConstraint("request_id", "listing_id", "version"),)
    request_id: Mapped[str] = mapped_column(ForeignKey("client_requests.id"))
    listing_id: Mapped[str] = mapped_column(ForeignKey("car_listings.id"))
    version: Mapped[int] = mapped_column(Integer)
    data: Mapped[dict[str, Any]] = mapped_column(JSON)


class CommercialProposal(Identity, Base):
    __tablename__ = "commercial_proposals"
    calculation_id: Mapped[str] = mapped_column(ForeignKey("price_calculations.id"))
    request_id: Mapped[str] = mapped_column(ForeignKey("client_requests.id"))
    version: Mapped[int] = mapped_column(Integer)
    path: Mapped[str] = mapped_column(String(500))


class SellerMessageDraft(Identity, Base):
    __tablename__ = "seller_message_drafts"
    request_id: Mapped[str] = mapped_column(ForeignKey("client_requests.id"))
    listing_id: Mapped[str] = mapped_column(ForeignKey("car_listings.id"))
    language: Mapped[str] = mapped_column(String(10))
    text: Mapped[str] = mapped_column(String(10000))


class AuditEvent(Identity, Base):
    __tablename__ = "audit_events"
    actor_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(String(100))
    target_id: Mapped[str] = mapped_column(String(36))
