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

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel, ConfigDict

from backend.app.database import SESSION
from backend.app.dependencies import require_roles
from backend.app.models import User, UserRole
from backend.app.models.notification import Notification, NotificationType
from backend.app.models.device_token import DeviceToken
from backend.app.schemas.responses import Message, StatusMessage, errors
from backend.app.services import deliveries, finance_reminders
from backend.app.services.notification_service import mark_all_as_read
from backend.app.services.parent_rights import readable

router = APIRouter(prefix="/notifications", tags=["Notifications"], responses=errors(401, 403))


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
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    current_user: User = Depends(require_roles([UserRole.MUDUR, UserRole.OGRETMEN, UserRole.OGRENCI_KOCU, UserRole.REHBERLIKCI, UserRole.OGRENCI, UserRole.VELI])),
    db: AsyncSession = SESSION,
):
    """Giriş yapan kullanıcının bildirimlerini listeler. Zamanı geldiyse önce kurumun taksit hatırlatmalarını tarar."""
    tenant_id, user_id = current_user.tenant_id, current_user.id
    await finance_reminders.refresh(db, tenant_id)
    query = select(Notification).where(
        Notification.tenant_id == tenant_id,
        Notification.user_id == user_id, Notification.is_deleted.is_(False), readable(current_user),
    ).order_by(Notification.created_at.desc(), Notification.id).offset(offset).limit(limit)

    if unread_only:
        query = query.where(Notification.is_read.is_(False))

    result = await db.execute(query)
    notifications = result.scalars().all()
    return notifications


@router.post("/device-token", response_model=StatusMessage, status_code=status.HTTP_201_CREATED, responses=errors(409))
async def register_device_token(
    request: Request,
    payload: DeviceTokenCreate,
    current_user: User = Depends(require_roles([UserRole.MUDUR, UserRole.OGRETMEN, UserRole.OGRENCI_KOCU, UserRole.REHBERLIKCI, UserRole.OGRENCI, UserRole.VELI])),
    db: AsyncSession = SESSION,
):
    """
    Mobil veya web uygulamasından gelen Firebase (FCM) token'ını 
    giriş yapan kullanıcıyla eşleştirerek veritabanına kaydeder/günceller.
    """
    await deliveries.need_push(db, current_user.tenant_id)
    result = await db.execute(
        select(DeviceToken).where(DeviceToken.tenant_id == current_user.tenant_id,
                                  DeviceToken.fcm_token == payload.fcm_token)
    )
    existing_token = result.scalar_one_or_none()

    if existing_token:
        if existing_token.user_id != current_user.id:
            existing_token.user_id = current_user.id
            existing_token.tenant_id = current_user.tenant_id
        existing_token.session_id = request.state.session_id
        await db.commit()
        return {"status": "success", "message": "Cihaz token'ı zaten kayıtlı ve güncellendi."}

    new_token = DeviceToken(
        tenant_id=current_user.tenant_id,
        user_id=current_user.id,
        fcm_token=payload.fcm_token,
        session_id=request.state.session_id,
    )
    
    db.add(new_token)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(409, "Cihaz kaydedilemedi.") from exc
    return {"status": "success", "message": "Cihaz kaydedildi."}


@router.patch("/{notification_id}/read", response_model=Message, status_code=status.HTTP_200_OK, responses=errors(404))
async def mark_notification_read(
    notification_id: uuid.UUID,
    current_user: User = Depends(require_roles([UserRole.MUDUR, UserRole.OGRETMEN, UserRole.OGRENCI_KOCU, UserRole.REHBERLIKCI, UserRole.OGRENCI, UserRole.VELI])),
    db: AsyncSession = SESSION,
):
    """Tek bir bildirimi okundu olarak işaretler."""
    notification = (
        await db.execute(
            select(Notification).where(
                Notification.id == notification_id,
                Notification.tenant_id == current_user.tenant_id,
                Notification.user_id == current_user.id, Notification.is_deleted.is_(False), readable(current_user),
            )
        )
    ).scalar_one_or_none()

    if not notification:
        raise HTTPException(status_code=404, detail="Bildirim bulunamadı.")

    notification.is_read = True
    await db.commit()
    return {"message": "Bildirim okundu olarak işaretlendi."}


@router.patch("/read-all", response_model=Message, status_code=status.HTTP_200_OK)
async def mark_all_notifications_read(
    current_user: User = Depends(require_roles([UserRole.MUDUR, UserRole.OGRETMEN, UserRole.OGRENCI_KOCU, UserRole.REHBERLIKCI, UserRole.OGRENCI, UserRole.VELI])),
    db: AsyncSession = SESSION,
):
    """Kullanıcının tüm bildirimlerini tek seferde okundu olarak işaretler."""
    updated_count = await mark_all_as_read(db, current_user.tenant_id, current_user.id)
    return {"message": f"{updated_count} adet bildirim okundu olarak işaretlendi."}
