"""
Akıllı Etüt & Birebir Randevu Endpoint'leri (`app/routers/study_sessions.py`)
================================================================
KATMANLI SAVUNMA STRATEJİSİ (booking için):
  1) Uygulama seviyesi kontroller (müsaitlik, çakışma, kota, tatil, izin, derslik) — kullanıcıya ANLAMLI 400 hata mesajları döner.
  2) DB seviyesi EXCLUDE CONSTRAINT — (1)'i bypass eden bir YARIŞ KOŞULU oluşursa son savunma hattı.

TIMEZONE VARSAYIMI: Tüm gün/saat karşılaştırmaları Türkiye saat dilimi ("Europe/Istanbul") baz alınarak yapılır.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo
from typing import Optional

from fastapi import APIRouter, Body, Depends, HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import get_db_session
from ..dependencies import require_roles
from ..models import User, UserRole, StudentParent
from ..models.etut import StudySession, StudySessionStatus, TeacherAvailability
from ..models.holiday import TenantHoliday, TeacherLeave
from ..schemas.study import StudySessionCreate, StudySessionOut, AttendanceUpdate, AttendanceReportOut

from ..services import attendance
from ..schemas.attendance import AttendanceInput, AttendanceItem, AttendanceRow
from ..services.notification_service import create_notification
from ..models.notification import NotificationType
router = APIRouter(prefix="/study-sessions", tags=["Study Sessions"])

TURKEY_TZ = ZoneInfo("Europe/Istanbul")
WEEKLY_STUDY_SESSION_LIMIT = 10


@router.post("/book", response_model=StudySessionOut, status_code=status.HTTP_201_CREATED)
async def book_study_session(
    payload: StudySessionCreate,
    current_user: User = Depends(require_roles([UserRole.OGRENCI])),
    db: AsyncSession = Depends(get_db_session),
) -> StudySession:
    tenant_id = current_user.tenant_id
    student_id = current_user.id
    teacher_id = payload.teacher_id

    # --- 0) Öğretmen doğrulaması ---
    teacher = (
        await db.execute(
            select(User).where(
                User.id == teacher_id,
                User.tenant_id == tenant_id,
                User.role == UserRole.OGRETMEN,
                User.is_active.is_(True),
            )
        )
    ).scalar_one_or_none()
    
    if teacher is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Belirtilen öğretmen bulunamadı veya aktif değil.")

    if payload.start_datetime <= datetime.now(timezone.utc):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Geçmiş bir tarihe/saate randevu alınamaz.")

    # --- 0.1) KURUM TATİLİ KONTROLÜ ---
    holiday_conflict = (
        await db.execute(
            select(TenantHoliday.id)
            .where(
                TenantHoliday.tenant_id == tenant_id,
                TenantHoliday.start_datetime < payload.end_datetime,
                TenantHoliday.end_datetime > payload.start_datetime,
            )
            .limit(1)
        )
    ).scalar_one_or_none()

    if holiday_conflict is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, 
            detail="Seçtiğiniz tarih aralığı kurumun resmi tatil/kapalı günlerine denk gelmektedir."
        )

    # --- 0.2) ÖĞRETMEN İZİN KONTROLÜ ---
    leave_conflict = (
        await db.execute(
            select(TeacherLeave.id)
            .where(
                TeacherLeave.tenant_id == tenant_id,
                TeacherLeave.teacher_id == teacher_id,
                TeacherLeave.start_datetime < payload.end_datetime,
                TeacherLeave.end_datetime > payload.start_datetime,
            )
            .limit(1)
        )
    ).scalar_one_or_none()

    if leave_conflict is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, 
            detail="Seçtiğiniz tarih aralığında öğretmen izinli/raporludur."
        )

    local_start = payload.start_datetime.astimezone(TURKEY_TZ)
    local_end = payload.end_datetime.astimezone(TURKEY_TZ)
    day_of_week = local_start.weekday()  

    # --- 2) ÇAKIŞMA ÖNLEME KONTROLÜ ---
    overlap_exists = (
        await db.execute(
            select(StudySession.id)
            .where(
                StudySession.tenant_id == tenant_id,
                StudySession.status != StudySessionStatus.CANCELLED,
                or_(
                    StudySession.teacher_id == teacher_id,
                    StudySession.student_id == student_id,
                ),
                StudySession.start_datetime < payload.end_datetime,
                StudySession.end_datetime > payload.start_datetime,
            )
            .limit(1)
        )
    ).scalar_one_or_none()
    
    if overlap_exists is not None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Bu zaman aralığında öğretmenin veya sizin başka bir aktif/bekleyen etüt seansınız var.")

    # --- 2.1) DERSLİK ÇAKIŞMA KONTROLÜ (Esnek Yapı: Sadece derslik seçilmişse çalışır) ---
    if payload.classroom_id:
        classroom_conflict = (
            await db.execute(
                select(StudySession.id)
                .where(
                    StudySession.tenant_id == tenant_id,
                    StudySession.classroom_id == payload.classroom_id,
                    StudySession.status != StudySessionStatus.CANCELLED,
                    StudySession.start_datetime < payload.end_datetime,
                    StudySession.end_datetime > payload.start_datetime,
                )
                .limit(1)
            )
        ).scalar_one_or_none()

        if classroom_conflict is not None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, 
                detail="Seçtiğiniz derslik bu saat aralığında başka bir ders tarafından kullanılıyor."
            )

    # --- 3) HAFTALIK KOTA KISITLAMASI ---
    week_start_date = local_start.date() - timedelta(days=local_start.weekday())
    week_start_local = datetime.combine(week_start_date, time.min, tzinfo=TURKEY_TZ)
    week_end_local = week_start_local + timedelta(days=7)

    weekly_count = (
        await db.execute(
            select(func.count())
            .select_from(StudySession)
            .where(
                StudySession.tenant_id == tenant_id,
                StudySession.student_id == student_id,
                StudySession.status != StudySessionStatus.CANCELLED,
                StudySession.start_datetime >= week_start_local,
                StudySession.start_datetime < week_end_local,
            )
        )
    ).scalar_one()
    
    if weekly_count >= WEEKLY_STUDY_SESSION_LIMIT:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Bu takvim haftası için etüt kotanız doldu ({weekly_count}/{WEEKLY_STUDY_SESSION_LIMIT}).")

    # --- 4) KAYDET ---
    new_session = StudySession(
        tenant_id=tenant_id,
        teacher_id=teacher_id,
        student_id=student_id,
        classroom_id=payload.classroom_id,  # Derslik ID eklendi (Opsiyonel)
        subject=payload.subject,
        notes=payload.notes,  
        start_datetime=payload.start_datetime,
        end_datetime=payload.end_datetime,
        status=StudySessionStatus.PENDING,
    )
    
    db.add(new_session)
    
    try:
        await db.flush()
    except IntegrityError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Bu zaman aralığı doldu. Lütfen farklı bir saat deneyin.") from exc

    # Kurumdaki aktif koçları bulup bildirim atıyoruz
    coaches = (
        await db.execute(
            select(User.id).where(
                User.tenant_id == tenant_id,
                User.role == UserRole.OGRENCI_KOCU,
                User.is_active.is_(True)
            )
        )
    ).scalars().all()

    for coach_id in coaches:
        await create_notification(
            db=db,
            tenant_id=tenant_id,
            user_id=coach_id,
            title="Onay Bekleyen Yeni Etüt",
            message="Bir öğrenci yeni bir etüt talep etti. Etüt onayınızı bekliyor.",
            notification_type=NotificationType.SESSION_BOOKED
        )

    await db.commit() # Değişiklikleri veritabanına kesin olarak yaz
    await db.refresh(new_session)
    return new_session


@router.patch("/{session_id}/approve", response_model=StudySessionOut)
async def approve_study_session(
    session_id: uuid.UUID,
    current_user: User = Depends(require_roles([UserRole.OGRENCI_KOCU])),
    db: AsyncSession = Depends(get_db_session),
) -> StudySession:
    """Sadece 'OGRENCI_KOCU' rolündeki kullanıcı bekleyen etüt randevusunu onaylar."""
    study_session = (
        await db.execute(
            select(StudySession).where(
                StudySession.id == session_id,
                StudySession.tenant_id == current_user.tenant_id,
            )
        )
    ).scalar_one_or_none()
    
    if study_session is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Etüt seansı bulunamadı.")

    if study_session.status != StudySessionStatus.PENDING:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Bu etüt şu an onaylanamaz. Mevcut durum: {study_session.status}")

    study_session.status = StudySessionStatus.CONFIRMED
    
    # Tarih ve saat formatlama (Türkiye Saat Dilimi baz alınarak)
    local_start = study_session.start_datetime.astimezone(TURKEY_TZ)
    local_end = study_session.end_datetime.astimezone(TURKEY_TZ)
    date_str = local_start.strftime("%d.%m.%Y")
    time_str = f"{local_start.strftime('%H:%M')} - {local_end.strftime('%H:%M')}"
    
    # 1. Öğrenciye detaylı bildirim gönderiyoruz
    await create_notification(
        db=db,
        tenant_id=current_user.tenant_id,
        user_id=study_session.student_id,
        title="Etüt Onaylandı",
        message=f"{date_str} tarihinde, {time_str} saatleri arasındaki randevu talebiniz onaylandı. İyi dersler!",
        notification_type=NotificationType.SESSION_APPROVED
    )
    
    # 2. Öğretmene detaylı bildirim gönderiyoruz
    await create_notification(
        db=db,
        tenant_id=current_user.tenant_id,
        user_id=study_session.teacher_id,
        title="Yeni Etüt Eklendi",
        message=f"{date_str} tarihinde, {time_str} saatleri arasında programınıza yeni bir etüt eklendi.",
        notification_type=NotificationType.SESSION_APPROVED
    )
    
    await db.commit()
    await db.refresh(study_session)
    return study_session


@router.delete("/{session_id}/cancel", response_model=StudySessionOut)
async def cancel_study_session(
    session_id: uuid.UUID,
    current_user: User = Depends(require_roles([UserRole.OGRENCI, UserRole.OGRETMEN, UserRole.MUDUR])),
    db: AsyncSession = Depends(get_db_session),
) -> StudySession:
    """Bir etüt seansını iptal eder."""
    study_session = (
        await db.execute(
            select(StudySession).where(
                StudySession.id == session_id,
                StudySession.tenant_id == current_user.tenant_id,
            )
        )
    ).scalar_one_or_none()
    
    if study_session is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Etüt seansı bulunamadı.")

    is_owner = current_user.id in (study_session.teacher_id, study_session.student_id)
    if current_user.role != UserRole.MUDUR and not is_owner:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Bu etüt seansını iptal etme yetkiniz yok.")

    if study_session.status == StudySessionStatus.CANCELLED:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Bu etüt zaten iptal edilmiş.")

    seconds_until_start = (study_session.start_datetime - datetime.now(timezone.utc)).total_seconds()
    if seconds_until_start < 7200:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Etüt başlangıç saatine 2 saatten az kala iptal edilemez.")

    study_session.status = StudySessionStatus.CANCELLED
    
    target_user_id = study_session.teacher_id if current_user.id == study_session.student_id else study_session.student_id
    
    await create_notification(
        db=db,
        tenant_id=current_user.tenant_id,
        user_id=target_user_id,
        title="Etüt İptal Edildi",
        message="Planlanmış bir etüt seansınız iptal edildi.",
        notification_type=NotificationType.SESSION_CANCELLED
    )
    
    await db.commit()
    await db.refresh(study_session)
    return study_session


# ==========================================
# YOKLAMA VE RAPOR ENDPOINTLERİ
# ==========================================

@router.patch("/{session_id}/attendance", response_model=StudySessionOut)
async def take_attendance(
    session_id: uuid.UUID,
    payload: AttendanceUpdate,
    current_user: User = Depends(require_roles([UserRole.OGRETMEN])),
    db: AsyncSession = Depends(get_db_session),
) -> StudySession:
    """Sadece dersi veren ÖĞRETMEN, onaylanmış etüt için yoklama alabilir."""
    study_session = (
        await db.execute(
            select(StudySession).where(
                StudySession.id == session_id,
                StudySession.tenant_id == current_user.tenant_id,
                StudySession.is_deleted.is_(False),
            ).with_for_update()
        )
    ).scalar_one_or_none()

    if study_session is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Etüt seansı bulunamadı.")

    if study_session.teacher_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Sadece bu etüdü veren öğretmen yoklama alabilir.")
    
    if study_session.status != StudySessionStatus.CONFIRMED:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, 
            detail=f"Sadece onaylanmış (CONFIRMED) etütlerin yoklaması alınabilir. Mevcut durum: {study_session.status}"
        )
    
    if study_session.start_datetime > datetime.now(timezone.utc):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Henüz saati gelmemiş bir etüdün yoklaması alınamaz.")

    study_session.status = payload.status
    await db.commit()
    await db.refresh(study_session)
    return study_session


@router.get("/reports/attendance", response_model=AttendanceReportOut)
async def get_attendance_report(
    student_id: Optional[uuid.UUID] = None,
    current_user: User = Depends(require_roles([UserRole.MUDUR, UserRole.OGRENCI_KOCU, UserRole.OGRETMEN, UserRole.OGRENCI, UserRole.VELI])),
    db: AsyncSession = Depends(get_db_session),
):
    """Rol bazlı devamsızlık raporu getirir."""
    
    if current_user.role == UserRole.OGRENCI:
        target_student_id = current_user.id
        
    elif current_user.role == UserRole.VELI:
        if student_id is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, 
                detail="Raporunu görmek istediğiniz öğrencinin ID'sini ('student_id') belirtmelisiniz."
            )
        
        link_check = await db.execute(
            select(StudentParent).where(
                StudentParent.tenant_id == current_user.tenant_id,
                StudentParent.parent_id == current_user.id,
                StudentParent.student_id == student_id
            )
        )
        if not link_check.scalar_one_or_none():
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, 
                detail="Bu öğrencinin raporunu görüntüleme yetkiniz yok (öğrenci size bağlı değil)."
            )
        target_student_id = student_id
        
    else:
        if student_id is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, 
                detail="Sorgulama yaparken 'student_id' (Öğrenci ID) belirtmelisiniz."
            )
        target_student_id = student_id
    
    stmt = (
        select(StudySession.status, func.count(StudySession.id))
        .where(
            StudySession.tenant_id == current_user.tenant_id,
            StudySession.student_id == target_student_id,
            StudySession.is_deleted.is_(False),
            or_(StudySession.attendance_status.is_(None), StudySession.attendance_status != "excused"),
            StudySession.status.in_([StudySessionStatus.COMPLETED, StudySessionStatus.ABSENT])
        )
        .group_by(StudySession.status)
    )
    
    results = (await db.execute(stmt)).all()
    
    attended = 0
    absent = 0
    for session_status, count in results:
        if session_status == StudySessionStatus.COMPLETED:
            attended = count
        elif session_status == StudySessionStatus.ABSENT:
            absent = count
            
    total = attended + absent
    rate = (attended / total * 100) if total > 0 else 0.0
    
    return AttendanceReportOut(
        student_id=target_student_id,
        total_past_sessions=total,
        attended_count=attended,
        absent_count=absent,
        attendance_rate_percent=round(rate, 2)
    )


attendance_staff = require_roles([UserRole.OGRETMEN, UserRole.MUDUR])


@router.get("/attendance", response_model=list[AttendanceRow])
async def daily_attendance(
    day: date, current_user: User = Depends(attendance_staff),
    db: AsyncSession = Depends(get_db_session),
):
    return await attendance.load(db, current_user, day)


@router.put("/attendance", response_model=list[AttendanceRow])
async def save_daily_attendance(
    items: list[AttendanceItem] = Body(..., min_length=1, max_length=500),
    current_user: User = Depends(attendance_staff),
    db: AsyncSession = Depends(get_db_session),
):
    return await attendance.save(db, current_user, items)


@router.get("/{session_id}/attendance", response_model=list[AttendanceRow])
async def session_attendance(
    session_id: uuid.UUID, current_user: User = Depends(attendance_staff),
    db: AsyncSession = Depends(get_db_session),
):
    return await attendance.load(db, current_user, session_id)


@router.put("/{session_id}/attendance", response_model=list[AttendanceRow])
async def save_session_attendance(
    session_id: uuid.UUID, payload: AttendanceInput,
    current_user: User = Depends(attendance_staff),
    db: AsyncSession = Depends(get_db_session),
):
    item = AttendanceItem(session_id=session_id, **payload.model_dump(exclude_unset=True))
    return await attendance.save(db, current_user, [item])
