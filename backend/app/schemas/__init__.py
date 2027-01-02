from uuid import UUID
from typing import Optional
from pydantic import BaseModel, ConfigDict, EmailStr, Field
from backend.app.models import UserRole

class TenantResponse(BaseModel):
    id: UUID
    name: str
    subdomain: str
    is_active: bool

    model_config = ConfigDict(from_attributes=True)

class UserRegister(BaseModel):
    tenant_name: str
    subdomain: str
    first_name: str
    last_name: str
    email: EmailStr
    password: str
    tc_no: Optional[str] = None
    phone: Optional[str] = None

class UserLogin(BaseModel):
    email: EmailStr
    password: str
    subdomain: Optional[str] = None
    second_code: str = Field("", max_length=40, repr=False)  # Hesapta iki adımlı doğrulama açıksa.

class UserResponse(BaseModel):
    id: UUID
    tenant_id: UUID
    first_name: str
    last_name: str
    email: EmailStr
    role: UserRole
    is_active: bool

    model_config = ConfigDict(from_attributes=True)

class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"
    subdomain: str
    