"""Request and response schemas for expense line items."""

from datetime import date
from decimal import Decimal
from typing import Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ExpenseCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: str = Field(min_length=1, max_length=100)
    vendor_name: str = Field(min_length=1, max_length=200)
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    transaction_date: date
    description: Optional[str] = None
    payment_method: Optional[str] = Field(default=None, max_length=50)
    tax_amount: Decimal = Field(
        default=Decimal("0.00"),
        ge=0,
        max_digits=12,
        decimal_places=2,
    )
    invoice_number: Optional[str] = Field(default=None, max_length=100)

    @field_validator("category", "vendor_name")
    @classmethod
    def reject_blank_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("This field must not be blank.")
        return value


class ExpenseUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: Optional[str] = Field(default=None, min_length=1, max_length=100)
    vendor_name: Optional[str] = Field(default=None, min_length=1, max_length=200)
    amount: Optional[Decimal] = Field(
        default=None,
        gt=0,
        max_digits=12,
        decimal_places=2,
    )
    currency: Optional[str] = Field(default=None, pattern=r"^[A-Z]{3}$")
    transaction_date: Optional[date] = None
    description: Optional[str] = None
    payment_method: Optional[str] = Field(default=None, max_length=50)
    tax_amount: Optional[Decimal] = Field(
        default=None,
        ge=0,
        max_digits=12,
        decimal_places=2,
    )
    invoice_number: Optional[str] = Field(default=None, max_length=100)

    @field_validator("category", "vendor_name")
    @classmethod
    def reject_blank_text(cls, value: Optional[str]) -> Optional[str]:
        if value is not None and not value.strip():
            raise ValueError("This field must not be blank.")
        return value


class ExpenseRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    category: str
    vendor_name: str
    amount: Decimal
    currency: str
    transaction_date: date
    description: Optional[str]
    payment_method: Optional[str]
    tax_amount: Decimal
    invoice_number: Optional[str]
