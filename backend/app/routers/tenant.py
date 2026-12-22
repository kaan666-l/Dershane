"""
Kurum (Tenant) Yönetim Ayarları (`app/routers/tenant.py`)
================================================================
Kurum müdürlerinin kendi SMTP ve marka ayarlarını güncelleyebileceği uç noktalar.
"""

from __future__ import annotations
    
import uuid

from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, EmailStr, Field
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.database import get_db_session
from backend.app.dependencies import require_roles
from backend.app.models import User, UserRole
from backend.app.models.user import Tenant

router = APIRouter(prefix="/tenants", tags=["Tenant Settings"])


class Visibility(BaseModel):
    search_visible: bool


@router.get("/me/visibility", response_model=Visibility)
async def get_visibility(
    user: User = Depends(require_roles([UserRole.MUDUR])),
    db: AsyncSession = Depends(get_db_session),
):
    tenant = await db.get(Tenant, user.tenant_id)
    return Visibility(search_visible=tenant.search_visible)


@router.patch("/me/visibility", response_model=Visibility)
async def set_visibility(
    data: Visibility, user: User = Depends(require_roles([UserRole.MUDUR])),
    db: AsyncSession = Depends(get_db_session),
):
    tenant = await db.get(Tenant, user.tenant_id)
    tenant.search_visible = data.search_visible
    await db.commit()
    return data


class TenantSmtpUpdate(BaseModel):
    smtp_server: Optional[str] = Field(None, max_length=255, pattern=r"^[a-zA-Z0-9.-]+$")
    smtp_port: Optional[int] = Field(None, ge=1, le=65535)
    smtp_username: Optional[str] = Field(None, min_length=1, max_length=255, pattern=r"^[^\r\n]+$")
    smtp_password: Optional[str] = Field(None, min_length=1, max_length=1024, repr=False)
    smtp_from_email: Optional[EmailStr] = None


class TenantSettingsOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    
    id: uuid.UUID
    name: str
    smtp_server: Optional[str] = None
    smtp_port: Optional[int] = None
    smtp_username: Optional[str] = None
    smtp_from_email: Optional[str] = None
    # Güvenlik açısından şifreyi (smtp_password) dışarıya (response olarak) asla dönmüyoruz!


@router.get("/me/smtp-settings", response_model=TenantSettingsOut)
async def get_tenant_smtp_settings(
    current_user: User = Depends(require_roles([UserRole.MUDUR])),
    db: AsyncSession = Depends(get_db_session),
):
    """
    Giriş yapan müdürün bağlı olduğu kurumun mevcut SMTP ayarlarını getirir.
    """
    tenant = await db.get(Tenant, current_user.tenant_id)
    if not tenant:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Kurum kaydı bulunamadı.",
        )
    return tenant


@router.patch("/me/smtp-settings", response_model=TenantSettingsOut)
async def update_tenant_smtp_settings(
    payload: TenantSmtpUpdate,
    current_user: User = Depends(require_roles([UserRole.MUDUR])),
    db: AsyncSession = Depends(get_db_session),
):
    """
    Kurum müdürünün kendi özel SMTP sunucu ve şifre bilgilerini güncellemesini sağlar.
    Değer gönderilmeyen alanlar değiştirilmez (Partial update).
    """
    tenant = await db.get(Tenant, current_user.tenant_id)
    if not tenant:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Kurum kaydı bulunamadı.",
        )

    # Gelen verileri güncelle (Eğer alan None değilse)
    update_data = payload.model_dump(exclude_unset=True)
    if any(key in update_data and update_data[key] != getattr(tenant, key)
           for key in ("smtp_server", "smtp_port", "smtp_username")) and "smtp_password" not in update_data:
        raise HTTPException(422, "Sunucu, port veya kullanıcı değiştiğinde parolayı yeniden girin.")
    for field, value in update_data.items():
        setattr(tenant, field, value)

    if any((tenant.smtp_server, tenant.smtp_port, tenant.smtp_username, tenant.smtp_password, tenant.smtp_from_email)):
        if not (tenant.smtp_server and tenant.smtp_username and tenant.smtp_password):
            raise HTTPException(422, "Kurum SMTP ayarları için sunucu, kullanıcı ve parola gerekli.")
    await db.commit()
    await db.refresh(tenant)

    return tenant