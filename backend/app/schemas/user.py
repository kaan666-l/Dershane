from __future__ import annotations

import uuid
from pydantic import BaseModel, EmailStr
from backend.app.models import UserRole


class UserCreate(BaseModel):
    """Müdürün yeni kullanıcı (Öğrenci, Öğretmen vb.) oluştururken 
    göndereceği verileri doğrulayan şema."""
    email: EmailStr
    password: str
    first_name: str
    last_name: str
    role: UserRole = UserRole.OGRENCI  # Varsayılan olarak öğrenci atanır
    tc_no: str | None = None
    phone: str | None = None


class UserResponse(BaseModel):
    """API üzerinden dışarıya döndürülecek güvenli kullanıcı yanıt şeması."""
    id: str
    tenant_id: str
    email: str
    first_name: str | None = None
    last_name: str | None = None
    role: UserRole
    is_active: bool

    class Config:
        from_attributes = True  # SQLAlchemy ORM nesnelerini Pydantic modeline otomatik çevirir


class StudentParentLinkRequest(BaseModel):
    """Müdür veya Rehberlikçinin, bir öğrenciyi bir veliye 
    bağlarken kullanacağı istek şeması."""
    student_id: uuid.UUID
    parent_id: uuid.UUID