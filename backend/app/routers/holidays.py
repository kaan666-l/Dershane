"""
Tatil ve İzin Yönetim Endpoint'leri (`app/routers/holidays.py`)
================================================================
Müdürün kurum tatillerini ve öğretmen izinlerini yönettiği uç noktalar.
"""

from __future__ import annotations

import uuid
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import AwareDatetime, BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.database import SESSION
from backend.app.dependencies import require_roles
from backend.app.models import User, UserRole
from backend.app.models.holiday import TenantHoliday, TeacherLeave
from ..schemas.responses import Message, Timestamp, errors
from ..services.lesson_changes import affected
from ..services.study_calendar import check_teacher, retire

router = APIRouter(prefix="/holidays", tags=["Holidays & Leaves"], responses=errors(401, 403))


class TenantHolidayCreate(BaseModel):
    name: str = Field(min_length=1, max_length=150, pattern=r"\S")
    start_datetime: AwareDatetime
    end_datetime: AwareDatetime

class TeacherLeaveCreate(BaseModel):
    teacher_id: uuid.UUID
    reason: Optional[str] = Field(default=None, max_length=255)
    start_datetime: AwareDatetime
    end_datetime: AwareDatetime


class HolidayCreated(Message):
    holiday_name: str


class ClosedInterval(BaseModel):
    id: uuid.UUID
    start_datetime: Timestamp
    end_datetime: Timestamp


class HolidayEntry(ClosedInterval):
    name: str


class LeaveEntry(ClosedInterval):
    teacher_id: uuid.UUID
    reason: str | None


class CalendarEntries(BaseModel):
    holidays: list[HolidayEntry]
    leaves: list[LeaveEntry]


@router.post("/", response_model=HolidayCreated, status_code=status.HTTP_201_CREATED, responses=errors(400))
async def create_tenant_holiday(
    payload: TenantHolidayCreate,
    current_user: User = Depends(require_roles([UserRole.MUDUR])),
    db: AsyncSession = SESSION,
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


@router.post("/teacher-leaves", response_model=Message, status_code=status.HTTP_201_CREATED, responses=errors(400, 404))
async def create_teacher_leave(
    payload: TeacherLeaveCreate,
    current_user: User = Depends(require_roles([UserRole.MUDUR])),
    db: AsyncSession = SESSION,
):
    """Sadece MUDUR bir öğretmen için izin/rapor kaydı oluşturur."""
    if payload.start_datetime >= payload.end_datetime:
        raise HTTPException(status_code=400, detail="Başlangıç zamanı bitiş zamanından sonra olamaz.")

    await check_teacher(db, current_user.tenant_id, payload.teacher_id, lock=True)
    leave = TeacherLeave(
        tenant_id=current_user.tenant_id,
        teacher_id=payload.teacher_id,
        reason=payload.reason,
        start_datetime=payload.start_datetime,
        end_datetime=payload.end_datetime
    )
    db.add(leave)
    await db.commit()
    waiting = sum(hour["teacher_id"] == payload.teacher_id for hour in (await affected(db, current_user.tenant_id))["lessons"])
    return {"message": "Öğretmen izin kaydı başarıyla oluşturuldu." + (
        f" Bu öğretmenin karar bekleyen {waiting} dersi var. Ders Programı sayfasında öğretmenini veya saatini değiştirin." if waiting else "")}


@router.get("/", response_model=CalendarEntries)
async def calendar_entries(actor: User = Depends(require_roles([UserRole.MUDUR])),
                           db: AsyncSession = SESSION):
    result = {}
    for key, model, columns in (
        ("holidays", TenantHoliday, [TenantHoliday.name]),
        ("leaves", TeacherLeave, [TeacherLeave.teacher_id, TeacherLeave.reason]),
    ):
        query = select(model.id, model.start_datetime, model.end_datetime, *columns).where(
            model.tenant_id == actor.tenant_id, model.is_deleted.is_(False),
        ).order_by(model.start_datetime.desc())
        result[key] = (await db.execute(query)).mappings().all()
    return result


@router.delete("/{holiday_id}", status_code=204, responses=errors(404))
async def remove_holiday(holiday_id: uuid.UUID, actor: User = Depends(require_roles([UserRole.MUDUR])),
                         db: AsyncSession = SESSION):
    await retire(db, TenantHoliday, actor.tenant_id, holiday_id)


@router.delete("/teacher-leaves/{leave_id}", status_code=204, responses=errors(404))
async def remove_leave(leave_id: uuid.UUID, actor: User = Depends(require_roles([UserRole.MUDUR])),
                       db: AsyncSession = SESSION):
    await retire(db, TeacherLeave, actor.tenant_id, leave_id)
