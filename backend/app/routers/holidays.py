"""
Tatil ve İzin Yönetim Endpoint'leri (`app/routers/holidays.py`)
================================================================
Müdürün kurum tatillerini ve öğretmen izinlerini yönettiği uç noktalar.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.database import get_db_session
from backend.app.dependencies import require_roles
from backend.app.models import User, UserRole
from backend.app.models.holiday import TenantHoliday, TeacherLeave

router = APIRouter(prefix="/holidays", tags=["Holidays & Leaves"])

# İstek Şemaları (İstersen schemas altına da taşıyabilirsin)
class TenantHolidayCreate(BaseModel):
    name: str
    start_datetime: datetime
    end_datetime: datetime

class TeacherLeaveCreate(BaseModel):
    teacher_id: uuid.UUID
    reason: Optional[str] = None
    start_datetime: datetime
    end_datetime: datetime


@router.post("/", status_code=status.HTTP_201_CREATED)
async def create_tenant_holiday(
    payload: TenantHolidayCreate,
    current_user: User = Depends(require_roles([UserRole.MUDUR])),
    db: AsyncSession = Depends(get_db_session),
):
    """Sadece MUDUR kurum için resmi tatil/kapalı gün tanımlar."""
    if payload.start_datetime >= payload.end_datetime:
        raise HTTPException(status_code=400, detail="Başlangıç tarihi bitiş tarihinden sonra olamaz.")

    holiday = TenantHoliday(
        tenant_id=current_user.tenant_id,
        name=payload.name,
        start_datetime=payload.start_datetime,
        end_datetime=payload.end_datetime
    )
    db.add(holiday)
    await db.commit()
    return {"message": "Kurum tatili başarıyla eklendi.", "holiday_name": holiday.name}


@router.post("/teacher-leaves", status_code=status.HTTP_201_CREATED)
async def create_teacher_leave(
    payload: TeacherLeaveCreate,
    current_user: User = Depends(require_roles([UserRole.MUDUR])),
    db: AsyncSession = Depends(get_db_session),
):
    """Sadece MUDUR bir öğretmen için izin/rapor kaydı oluşturur."""
    if payload.start_datetime >= payload.end_datetime:
        raise HTTPException(status_code=400, detail="Başlangıç zamanı bitiş zamanından sonra olamaz.")

    leave = TeacherLeave(
        tenant_id=current_user.tenant_id,
        teacher_id=payload.teacher_id,
        reason=payload.reason,
        start_datetime=payload.start_datetime,
        end_datetime=payload.end_datetime
    )
    db.add(leave)
    await db.commit()
    return {"message": "Öğretmen izin kaydı başarıyla oluşturuldu."}