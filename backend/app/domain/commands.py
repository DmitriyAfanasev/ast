"""HTTP input contracts. Internal ORM entities never define request validation."""

from typing import Literal

from pydantic import BaseModel, Field

from app.domain.enums import (
    BuyerType,
    CalculationMode,
    MessageLanguage,
    PurchasePurpose,
    RequestStatus,
    UserRole,
)
from app.domain.schemas import CarListing, CarSearchFilters


class CreateRequest(BaseModel):
    filters: CarSearchFilters


class UpdateRequest(BaseModel):
    filters: CarSearchFilters | None = None
    status: RequestStatus | None = None
    assigned_user_id: str | None = Field(default=None, min_length=1, max_length=36)


class UserInput(BaseModel):
    telegram_id: int = Field(gt=0)
    name: str = Field(min_length=1, max_length=200)
    role: UserRole = UserRole.MANAGER
    department: str = Field(default="AST", min_length=1, max_length=100)
    active: bool = True


class UserUpdate(BaseModel):
    role: UserRole | None = None
    department: str | None = Field(default=None, min_length=1, max_length=100)
    active: bool | None = None


class CalculationInput(BaseModel):
    mode: Literal[CalculationMode.ESTIMATE, CalculationMode.DETAILED] = CalculationMode.DETAILED
    buyer_type: BuyerType = BuyerType.INDIVIDUAL
    purchase_purpose: PurchasePurpose = PurchasePurpose.PERSONAL


class MessageInput(BaseModel):
    language: MessageLanguage = MessageLanguage.DE


class ImportInput(BaseModel):
    url: str = Field(max_length=2048)


class ManualInput(BaseModel):
    listing: CarListing
