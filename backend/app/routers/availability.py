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
from datetime import time
import pandas as pd
import pdfplumber

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.database import get_db_session
from backend.app.dependencies import require_roles
from backend.app.models import User, UserRole
from backend.app.models.etut import TeacherAvailability

router = APIRouter(prefix="/availability", tags=["Teacher Availability"])


class AvailabilityCreate(BaseModel):
    teacher_id: uuid.UUID
    day_of_week: int  # 0 = Pazartesi, 1 = Salı, ..., 6 = Pazar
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


@router.post("/", response_model=AvailabilityOut, status_code=status.HTTP_201_CREATED)
async def create_teacher_availability(
    payload: AvailabilityCreate,
    current_user: User = Depends(require_roles([UserRole.MUDUR])),
    db: AsyncSession = Depends(get_db_session),
) -> TeacherAvailability:
    """Müdür, kurumundaki bir öğretmen için haftanın belirli bir günü müsaitlik aralığı ekler."""
    
    teacher = (
        await db.execute(
            select(User).where(
                User.id == payload.teacher_id,
                User.tenant_id == current_user.tenant_id,
                User.role == UserRole.OGRETMEN,
            )
        )
    ).scalar_one_or_none()

    if not teacher:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Öğretmen bulunamadı veya bu kurumda geçerli bir öğretmen değil.",
        )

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


@router.post("/upload-document/{teacher_id}", status_code=status.HTTP_201_CREATED)
async def upload_teacher_availability_document(
    teacher_id: uuid.UUID,
    file: UploadFile = File(...),
    current_user: User = Depends(require_roles([UserRole.MUDUR])),
    db: AsyncSession = Depends(get_db_session),
):
    """
    Müdürün yüklediği ders programından (dolu saatler) yola çıkarak, 
    kurum çalışma saatleri (08:00 - 18:00) arasındaki boş saatleri 
    öğretmenin müsaitliği olarak otomatik türetir ve kaydeder.
    """
    filename = file.filename.lower()
    if not filename.endswith(('.xlsx', '.xls', '.pdf')):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, 
            detail="Lütfen geçerli bir Excel (.xlsx, .xls) veya PDF (.pdf) dosyası yükleyin."
        )

    # Öğretmen kontrolü
    teacher = (
        await db.execute(
            select(User).where(
                User.id == teacher_id,
                User.tenant_id == current_user.tenant_id,
                User.role == UserRole.OGRETMEN,
            )
        )
    ).scalar_one_or_none()

    if not teacher:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Öğretmen bulunamadı veya bu kurumda geçerli bir öğretmen değil.",
        )

    contents = await file.read()
    busy_records = []

    try:
        # --- 1) EXCEL DOSYASINDAN DOLU SAATLERİ OKUMA ---
        if filename.endswith(('.xlsx', '.xls')):
            df = pd.read_excel(io.BytesIO(contents))
            required_columns = ["day_of_week", "start_time", "end_time"]
            for col in required_columns:
                if col not in df.columns:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST, 
                        detail=f"Excel dosyasında eksik zorunlu sütun: '{col}'"
                    )
            for _, row in df.iterrows():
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
                        header = [str(h).strip().lower() for h in table[0]] if table else []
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
        WORK_START = time(8, 0)
        WORK_END = time(19, 0)

        # Günlere göre (0-6) dolu saatleri grupla
        days_busy = {i: [] for i in range(7)}
        for b in busy_records:
            days_busy[b["day_of_week"]].append((b["start_time"], b["end_time"]))

        free_records = []
        for day, intervals in days_busy.items():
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
        return {"message": f"Ders programı analiz edildi. Dolu saatler hariç tutularak {added_count} adet boş müsaitlik zaman dilimi başarıyla türetilip kaydedildi."}

    except HTTPException as he:
        raise he
    except Exception as e:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, 
            detail=f"Ders programı işlenirken hata oluştu: {str(e)}"
        )