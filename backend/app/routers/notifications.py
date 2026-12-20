"""
Bildirim Endpoint'leri (`app/routers/notifications.py`)
================================================================
Kullanıcıların kendi bildirimlerini listeleyebildiği, okundu işaretleyebildiği
ve FCM (Push) cihaz token'larını kaydedebildiği API uçları.
"""

from __future__ import annotations

import uuid
from typing import List
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel, ConfigDict

from backend.app.database import get_db_session
from backend.app.dependencies import require_roles
from backend.app.models import User, UserRole
from backend.app.models.notification import Notification, NotificationType
from backend.app.models.device_token import DeviceToken
from backend.app.services.notification_service import mark_all_as_read

router = APIRouter(prefix="/notifications", tags=["Notifications"])


# --- Pydantic Şemaları ---

class NotificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    message: str
    type: NotificationType
    is_read: bool
    created_at: datetime
    reference_id: uuid.UUID | None = None
    reference_type: str | None = None


class DeviceTokenCreate(BaseModel):
    fcm_token: str


# --- Endpoint'ler ---

@router.get("/", response_model=List[NotificationOut])
async def get_my_notifications(
    unread_only: bool = False,
    limit: int = 50,
    current_user: User = Depends(require_roles([UserRole.MUDUR, UserRole.OGRETMEN, UserRole.OGRENCI_KOCU, UserRole.OGRENCI, UserRole.VELI])),
    db: AsyncSession = Depends(get_db_session),
):
    """Giriş yapan kullanıcının bildirimlerini listeler."""
    query = select(Notification).where(
        Notification.tenant_id == current_user.tenant_id,
        Notification.user_id == current_user.id
    ).order_by(Notification.created_at.desc()).limit(limit)

    if unread_only:
        query = query.where(Notification.is_read.is_(False))

    result = await db.execute(query)
    notifications = result.scalars().all()
    return notifications


@router.post("/device-token", status_code=status.HTTP_201_CREATED)
async def register_device_token(
    payload: DeviceTokenCreate,
    current_user: User = Depends(require_roles([UserRole.MUDUR, UserRole.OGRETMEN, UserRole.OGRENCI_KOCU, UserRole.OGRENCI, UserRole.VELI])),
    db: AsyncSession = Depends(get_db_session),
):
    """
    Mobil veya web uygulamasından gelen Firebase (FCM) token'ını 
    giriş yapan kullanıcıyla eşleştirerek veritabanına kaydeder/günceller.
    """
    result = await db.execute(
        select(DeviceToken).where(DeviceToken.fcm_token == payload.fcm_token)
    )
    existing_token = result.scalar_one_or_none()

    if existing_token:
        if existing_token.user_id != current_user.id:
            existing_token.user_id = current_user.id
            existing_token.tenant_id = current_user.tenant_id
            await db.commit()
        return {"status": "success", "message": "Cihaz token'ı zaten kayıtlı ve güncellendi."}

    new_token = DeviceToken(
        tenant_id=current_user.tenant_id,
        user_id=current_user.id,
        fcm_token=payload.fcm_token
    )
    
    db.add(new_token)
    await db.commit()

    return {"status": "success", "message": "Cihaz token'ı başarıyla kaydedildi. Push bildirimler aktif!"}


@router.patch("/{notification_id}/read", status_code=status.HTTP_200_OK)
async def mark_notification_read(
    notification_id: uuid.UUID,
    current_user: User = Depends(require_roles([UserRole.MUDUR, UserRole.OGRETMEN, UserRole.OGRENCI_KOCU, UserRole.OGRENCI, UserRole.VELI])),
    db: AsyncSession = Depends(get_db_session),
):
    """Tek bir bildirimi okundu olarak işaretler."""
    notification = (
        await db.execute(
            select(Notification).where(
                Notification.id == notification_id,
                Notification.tenant_id == current_user.tenant_id,
                Notification.user_id == current_user.id
            )
        )
    ).scalar_one_or_none()

    if not notification:
        raise HTTPException(status_code=404, detail="Bildirim bulunamadı.")

    notification.is_read = True
    await db.commit()
    return {"message": "Bildirim okundu olarak işaretlendi."}


@router.patch("/read-all", status_code=status.HTTP_200_OK)
async def mark_all_notifications_read(
    current_user: User = Depends(require_roles([UserRole.MUDUR, UserRole.OGRETMEN, UserRole.OGRENCI_KOCU, UserRole.OGRENCI, UserRole.VELI])),
    db: AsyncSession = Depends(get_db_session),
):
    """Kullanıcının tüm bildirimlerini tek seferde okundu olarak işaretler."""
    updated_count = await mark_all_as_read(db, current_user.tenant_id, current_user.id)
    return {"message": f"{updated_count} adet bildirim okundu olarak işaretlendi."}