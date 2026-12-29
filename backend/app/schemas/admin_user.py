"""Admin-only account management schemas."""

from datetime import datetime
from typing import Literal, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

ManagedRole = Literal["EMPLOYEE", "MANAGER", "ADMIN"]


class AdminUserCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    employee_code: str = Field(min_length=1, max_length=50)
    full_name: str = Field(min_length=1, max_length=200)
    email: EmailStr
    department_id: UUID
    manager_id: Optional[UUID] = None
    role: ManagedRole
    password: str = Field(min_length=12, max_length=256)

    @field_validator("employee_code", "full_name")
    @classmethod
    def strip_required_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("This field must not be blank.")
        return cleaned

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: EmailStr) -> str:
        return str(value).strip().lower()


class AdminUserPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Optional[ManagedRole] = None
    is_active: Optional[bool] = None
    manager_id: Optional[UUID] = None


class AdminUserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    employee_code: str
    full_name: str
    email: str
    department_id: UUID
    manager_id: Optional[UUID]
    role: str
    is_active: bool
    updated_at: datetime


class DepartmentRead(BaseModel):
    id: UUID
    name: str
    code: str
