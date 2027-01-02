"""
Öğretmen Müsaitlik Yönetimi (`app/routers/availability.py`)
================================================================
Sadece MUDUR rolündeki kullanıcılar, Excel veya PDF formatındaki dosyalardan
öğretmenlerin ders programını (dolu saatler) yükleyerek aradaki boş saatleri
müsaitlik olarak otomatik türetebilir.
"""

from __future__ import annotations

import io
import uuid
from datetime import date, datetime, time, timezone
import pandas as pd
import pdfplumber

from fastapi import APIRouter, Depends, Query, File, HTTPException, UploadFile, status
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.database import get_db_session
from backend.app.dependencies import require_roles
from backend.app.models import User, UserRole
from backend.app.models.classroom import Classroom
from backend.app.models.etut import StudySession, StudySessionStatus, TeacherAvailability
from ..schemas.institution import preferences
from ..schemas.responses import Message, errors
from ..schemas.study import OpeningSlot, PersonName
from ..services.study_calendar import check_teacher, conflicts, retire, lesson_conflict, openings

router = APIRouter(prefix="/availability", tags=["Teacher Availability"], responses=errors(401, 403))


class AvailabilityCreate(BaseModel):
    teacher_id: uuid.UUID
    day_of_week: int = Field(ge=0, le=6)  # 0 = Pazartesi, 1 = Salı, ..., 6 = Pazar
    start_time: time
    end_time: time


class AvailabilityOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: uuid.UUID
    teacher_id: uuid.UUID
    day_of_week: int
    start_time: time
    end_time: time


class OpeningsWithSettings(BaseModel):
    slots: list[OpeningSlot]
    working_hours_configured: bool


class SlotCheck(BaseModel):
    blocked_reason: str | None


@router.get("/", response_model=list[AvailabilityOut])
async def list_availability(
    teacher_id: uuid.UUID,
    actor: User = Depends(require_roles([UserRole.MUDUR, UserRole.OGRETMEN, UserRole.OGRENCI_KOCU])),
    db: AsyncSession = Depends(get_db_session),
):
    if actor.role != UserRole.MUDUR and actor.id != teacher_id:
        raise HTTPException(403, "Yalnızca kendi programınızı görebilirsiniz.")
    return (await db.scalars(select(TeacherAvailability).where(
        TeacherAvailability.tenant_id == actor.tenant_id, TeacherAvailability.teacher_id == teacher_id,
        TeacherAvailability.is_deleted.is_(False),
    ).order_by(TeacherAvailability.day_of_week, TeacherAvailability.start_time))).all()


@router.get("/teachers", response_model=list[PersonName])
async def booking_teachers(actor: User = Depends(require_roles([UserRole.OGRENCI])),
                           db: AsyncSession = Depends(get_db_session)):
    rows = await db.execute(select(User.id, User.first_name, User.last_name).where(
        User.tenant_id == actor.tenant_id, User.is_active.is_(True),
        User.is_deleted.is_(False), User.role == UserRole.OGRETMEN).order_by(User.first_name))
    return rows.mappings().all()


# A plain list by default, an object with include_settings=true.
@router.get("/openings", response_model=list[OpeningSlot] | OpeningsWithSettings, responses=errors(404))
async def available_hours(
    teacher_id: uuid.UUID, day: date, include_settings: bool = False, days: int = Query(1, ge=1, le=7), classroom_id: uuid.UUID | None = None,
    actor: User = Depends(require_roles([UserRole.MUDUR, UserRole.OGRETMEN, UserRole.OGRENCI_KOCU, UserRole.OGRENCI])),
    db: AsyncSession = Depends(get_db_session),
):
    if actor.role in (UserRole.OGRETMEN, UserRole.OGRENCI_KOCU) and teacher_id != actor.id:
        raise HTTPException(403, "Yalnızca kendi programınızı görebilirsiniz.")
    await check_teacher(db, actor.tenant_id, teacher_id, allow_coach=actor.role != UserRole.OGRENCI)
    if classroom_id and (actor.role == UserRole.OGRENCI or not await db.scalar(select(Classroom.id).where(
        Classroom.tenant_id == actor.tenant_id, Classroom.id == classroom_id, Classroom.is_deleted.is_(False)))):
        raise HTTPException(404, "Derslik bulunamadı.")
    slots, configured = await openings(db, actor.tenant_id, teacher_id, day, days, classroom_id,
                                       actor.id if actor.role == UserRole.OGRENCI else None)
    if include_settings:
        return {"slots": slots, "working_hours_configured": configured}
    return slots


@router.get("/check", response_model=SlotCheck, responses=errors(404))
async def check_slot(
    teacher_id: uuid.UUID, start_datetime: AwareDatetime, end_datetime: AwareDatetime,
    actor: User = Depends(require_roles([UserRole.MUDUR, UserRole.OGRETMEN, UserRole.OGRENCI_KOCU])),
    db: AsyncSession = Depends(get_db_session),
):
    if actor.role != UserRole.MUDUR and actor.id != teacher_id:
        raise HTTPException(403, "Yalnızca kendi programınızı kontrol edebilirsiniz.")
    await check_teacher(db, actor.tenant_id, teacher_id)
    key = (teacher_id, start_datetime, end_datetime)
    blocked = await conflicts(db, actor.tenant_id, {key})
    reason = blocked.get(key)
    if not reason and await lesson_conflict(db, actor.tenant_id, *key, []):
        reason = "Ders programıyla çakışıyor."
    if not reason:
        if await db.scalar(select(StudySession.id).where(
            StudySession.tenant_id == actor.tenant_id, StudySession.teacher_id == teacher_id,
            StudySession.is_deleted.is_(False), StudySession.status != StudySessionStatus.CANCELLED,
            StudySession.start_datetime < end_datetime, StudySession.end_datetime > start_datetime,
        ).limit(1)):
            reason = "Bu saatte başka bir etüt veya görüşme var."
    return {"blocked_reason": reason}


@router.delete("/{record_id}", status_code=204, responses=errors(404))
async def remove_availability(record_id: uuid.UUID, actor: User = Depends(require_roles([UserRole.MUDUR])),
                              db: AsyncSession = Depends(get_db_session)):
    await retire(db, TeacherAvailability, actor.tenant_id, record_id)


@router.post("/", response_model=AvailabilityOut, status_code=status.HTTP_201_CREATED, responses=errors(404, 409, 422))
async def create_teacher_availability(
    payload: AvailabilityCreate,
    current_user: User = Depends(require_roles([UserRole.MUDUR])),
    db: AsyncSession = Depends(get_db_session),
) -> TeacherAvailability:
    """Müdür, kurumundaki bir öğretmen için haftanın belirli bir günü müsaitlik aralığı ekler."""
    
    if (payload.start_time.tzinfo or payload.end_time.tzinfo or payload.end_time <= payload.start_time):
        raise HTTPException(422, "Müsaitlik saatlerini TSİ ile ve artan sırada girin.")
    await check_teacher(db, current_user.tenant_id, payload.teacher_id, lock=True)
    if await db.scalar(select(TeacherAvailability.id).where(
        TeacherAvailability.tenant_id == current_user.tenant_id,
        TeacherAvailability.teacher_id == payload.teacher_id,
        TeacherAvailability.is_deleted.is_(False), TeacherAvailability.day_of_week == payload.day_of_week,
        TeacherAvailability.start_time < payload.end_time, TeacherAvailability.end_time > payload.start_time,
    ).limit(1)):
        raise HTTPException(409, "Bu saatlerde zaten müsaitlik kaydı var.")

    new_availability = TeacherAvailability(
        tenant_id=current_user.tenant_id,
        teacher_id=payload.teacher_id,
        day_of_week=payload.day_of_week,
        start_time=payload.start_time,
        end_time=payload.end_time,
    )

    db.add(new_availability)
    await db.commit()
    await db.refresh(new_availability)

    return new_availability


@router.post("/upload-document/{teacher_id}", response_model=Message, status_code=status.HTTP_201_CREATED,
             responses=errors(400, 404, 413))
async def upload_teacher_availability_document(
    teacher_id: uuid.UUID,
    file: UploadFile = File(...),
    current_user: User = Depends(require_roles([UserRole.MUDUR])),
    db: AsyncSession = Depends(get_db_session),
):
    """
    Müdürün yüklediği ders programından (dolu saatler) yola çıkarak, 
    kurum çalışma saatleri (08:00 - 19:00) arasındaki boş saatleri
    öğretmenin müsaitliği olarak otomatik türetir ve kaydeder.
    """
    filename = (file.filename or "").lower()
    if not filename.endswith(('.xlsx', '.xls', '.pdf')):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, 
            detail="Lütfen geçerli bir Excel (.xlsx, .xls) veya PDF (.pdf) dosyası yükleyin."
        )

    await check_teacher(db, current_user.tenant_id, teacher_id, lock=True)
    contents = await file.read(5 * 1024 * 1024 + 1)
    if len(contents) > 5 * 1024 * 1024:
        raise HTTPException(413, "Dosya en fazla 5 MB olabilir.")
    busy_records = []

    try:
        # --- 1) EXCEL DOSYASINDAN DOLU SAATLERİ OKUMA ---
        def column_name(value):
            key = str(value).strip().lower()
            return {"gün": "day_of_week", "başlangıç": "start_time", "bitiş": "end_time"}.get(key, key)

        if filename.endswith(('.xlsx', '.xls')):
            df = pd.read_excel(io.BytesIO(contents))
            df.columns = [column_name(value) for value in df.columns]
            required_columns = ["day_of_week", "start_time", "end_time"]
            for col in required_columns:
                if col not in df.columns:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST, 
                        detail="Excel dosyasında Gün, Başlangıç ve Bitiş sütunları bulunmalı."
                    )
            for _, row in df.iterrows():
                if not float(row["day_of_week"]).is_integer():
                    raise HTTPException(400, "Gün bir tam sayı olmalı.")
                busy_records.append({
                    "day_of_week": int(row["day_of_week"]),
                    "start_time": pd.to_datetime(str(row["start_time"])).time(),
                    "end_time": pd.to_datetime(str(row["end_time"])).time()
                })

        # --- 2) PDF DOSYASINDAN DOLU SAATLERİ OKUMA ---
        elif filename.endswith('.pdf'):
            with pdfplumber.open(io.BytesIO(contents)) as pdf:
                for page in pdf.pages:
                    tables = page.extract_tables()
                    for table in tables:
                        header = [column_name(h) for h in table[0]] if table else []
                        try:
                            day_idx = header.index("day_of_week")
                            start_idx = header.index("start_time")
                            end_idx = header.index("end_time")
                        except ValueError:
                            day_idx, start_idx, end_idx = 0, 1, 2

                        for row in table[1:]:
                            if len(row) > max(day_idx, start_idx, end_idx):
                                d_val = row[day_idx]
                                s_val = row[start_idx]
                                e_val = row[end_idx]
                                
                                if d_val and s_val and e_val:
                                    busy_records.append({
                                        "day_of_week": int(d_val),
                                        "start_time": pd.to_datetime(str(s_val)).time(),
                                        "end_time": pd.to_datetime(str(e_val)).time()
                                    })
            
            if not busy_records:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="PDF içinde okunabilir bir tablo veya uygun formatta ders programı verisi bulunamadı."
                )

        # --- 3) KURUM ÇALIŞMA SAATLERİ ARASINDAKİ BOŞLUKLARI TÜRETME (INVERSE ALGORITHM) ---
        hours = (await preferences(db, current_user.tenant_id)).get("hours", {})
        WORK_START = time.fromisoformat(hours.get("start", "08:00"))
        WORK_END = time.fromisoformat(hours.get("end", "19:00"))

        # Günlere göre (0-6) dolu saatleri grupla
        days_busy = {i: [] for i in range(7)}
        if not busy_records:
            raise HTTPException(400, "Program boş.")
        for b in busy_records:
            start, end = b["start_time"], b["end_time"]
            if b["day_of_week"] not in days_busy or start >= end:
                raise HTTPException(400, "Gün 0–6 arasında ve bitiş başlangıçtan sonra olmalı.")
            if start < WORK_END and end > WORK_START:
                days_busy[b["day_of_week"]].append((max(start, WORK_START), min(end, WORK_END)))

        free_records = []
        for day, intervals in days_busy.items():
            if day not in hours.get("days", range(7)):
                continue
            # Başlangıç saatine göre sırala
            intervals.sort(key=lambda x: x[0])
            
            current_time = WORK_START
            for start, end in intervals:
                if current_time < start:
                    # Arada boşluk var
                    free_records.append({
                        "day_of_week": day,
                        "start_time": current_time,
                        "end_time": start
                    })
                if end > current_time:
                    current_time = end
            
            # Günün son dersinden sonra kalan boşluk
            if current_time < WORK_END:
                free_records.append({
                    "day_of_week": day,
                    "start_time": current_time,
                    "end_time": WORK_END
                })

        # --- 4) TÜRETİLEN BOŞ SAATLERİ VERİTABANINA KAYDET ---
        if not free_records:
            raise HTTPException(400, "Boş aralık bulunamadı. Mevcut program korunuyor.")
        # A second import must not keep obsolete free slots.
        await db.execute(update(TeacherAvailability).where(
            TeacherAvailability.tenant_id == current_user.tenant_id,
            TeacherAvailability.teacher_id == teacher_id, TeacherAvailability.is_deleted.is_(False),
        ).values(is_deleted=True, deleted_at=datetime.now(timezone.utc)))
        added_count = 0
        for rec in free_records:
            new_availability = TeacherAvailability(
                tenant_id=current_user.tenant_id,
                teacher_id=teacher_id,
                day_of_week=rec["day_of_week"],
                start_time=rec["start_time"],
                end_time=rec["end_time"],
            )
            db.add(new_availability)
            added_count += 1

        await db.commit()
        return {"message": f"Öğretmen için {added_count} boş saat aralığı kaydedildi."}

    except HTTPException:
        raise
    except Exception as exc:
        await db.rollback()
        raise HTTPException(400, "Program okunamadı. Dosya biçimini ve saatleri kontrol edin.") from exc
