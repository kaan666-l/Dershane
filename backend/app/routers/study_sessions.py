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
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo
from typing import Optional

from fastapi import APIRouter, Body, Depends, HTTPException, status
from sqlalchemy import and_, select
from sqlalchemy.orm import aliased
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import get_db_session
from ..dependencies import require_roles
from ..models import User, UserRole, StudentParent
from ..models.etut import StudySession, StudySessionStatus, StudySessionStudent
from ..schemas.study import (
    AttendanceHistoryItem, AttendanceReportOut, AttendanceUpdate, StudyAssignment, StudySessionCreate, StudySessionOut,
)

from ..services import attendance, study_assignment
from ..services.study_calendar import require_available
from ..schemas.attendance import AttendanceInput, AttendanceItem, AttendanceRow
from ..services.notification_service import create_notification
from ..schemas.institution import Rules, preferences
from ..models.notification import NotificationType
router = APIRouter(prefix="/study-sessions", tags=["Study Sessions"])

TURKEY_TZ = ZoneInfo("Europe/Istanbul")


async def commit_session(db: AsyncSession, session: StudySession, tenant_id: uuid.UUID):
    # Read generated timestamps before COMMIT releases the transaction-local RLS context.
    await db.flush()
    saved = (await db.scalars(
        select(StudySession).where(StudySession.tenant_id == tenant_id, StudySession.id == session.id)
        .execution_options(populate_existing=True)
    )).one()
    response = StudySessionOut.model_validate(saved)
    await db.commit()
    return response


@router.post("/book", response_model=StudySessionOut, status_code=status.HTTP_201_CREATED)
async def book_study_session(
    payload: StudySessionCreate,
    current_user: User = Depends(require_roles([UserRole.OGRENCI])),
    db: AsyncSession = Depends(get_db_session),
) -> StudySessionOut:
    tenant_id = current_user.tenant_id
    student_id = current_user.id
    teacher_id = payload.teacher_id

    if payload.start_datetime <= datetime.now(timezone.utc):
        raise HTTPException(400, "Geçmiş bir tarihe/saate randevu alınamaz.")
    await study_assignment.validate_slot(db, tenant_id, payload, [student_id])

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

    return await commit_session(db, new_session, tenant_id)


@router.get("/requests")
async def pending_requests(
    actor: User = Depends(require_roles([UserRole.OGRENCI_KOCU])),
    db: AsyncSession = Depends(get_db_session),
):
    teacher = aliased(User)
    tenant = actor.tenant_id
    query = select(
        StudySession.id, StudySession.subject, StudySession.start_datetime, StudySession.end_datetime,
        (User.first_name + " " + User.last_name).label("student"),
        (teacher.first_name + " " + teacher.last_name).label("teacher"),
    ).select_from(StudySession).join(User, and_(
        User.id == StudySession.student_id, User.tenant_id == tenant, User.is_active, ~User.is_deleted,
    )).join(teacher, and_(
        teacher.id == StudySession.teacher_id, teacher.tenant_id == tenant, teacher.is_active, ~teacher.is_deleted,
    )).where(
        StudySession.tenant_id == tenant, ~StudySession.is_deleted, ~StudySession.is_coaching,
        StudySession.status == StudySessionStatus.PENDING, StudySession.start_datetime > datetime.now(timezone.utc),
    ).order_by(StudySession.start_datetime)
    return (await db.execute(query)).mappings().all()


@router.patch("/{session_id}/approve", response_model=StudySessionOut)
async def approve_study_session(
    session_id: uuid.UUID,
    current_user: User = Depends(require_roles([UserRole.OGRENCI_KOCU])),
    db: AsyncSession = Depends(get_db_session),
) -> StudySessionOut:
    """Sadece 'OGRENCI_KOCU' rolündeki kullanıcı bekleyen etüt randevusunu onaylar."""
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

    if study_session.status != StudySessionStatus.PENDING:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Bu etüt şu an onaylanamaz. Mevcut durum: {study_session.status}")

    await require_available(db, current_user.tenant_id, [study_session])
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
    
    return await commit_session(db, study_session, current_user.tenant_id)


@router.delete("/{session_id}/cancel", response_model=StudySessionOut)
async def cancel_study_session(
    session_id: uuid.UUID,
    current_user: User = Depends(require_roles([UserRole.OGRENCI, UserRole.OGRETMEN, UserRole.OGRENCI_KOCU, UserRole.MUDUR])),
    db: AsyncSession = Depends(get_db_session),
) -> StudySessionOut:
    """Bir etüt seansını iptal eder."""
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

    is_owner = current_user.id in (study_session.teacher_id, study_session.student_id)
    if current_user.role != UserRole.MUDUR and not is_owner:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Bu etüt seansını iptal etme yetkiniz yok.")

    if study_session.status == StudySessionStatus.CANCELLED:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Bu etüt zaten iptal edilmiş.")

    seconds_until_start = (study_session.start_datetime - datetime.now(timezone.utc)).total_seconds()
    hours = Rules(**(await preferences(db, current_user.tenant_id)).get("rules", {})).cancellation
    if study_session.status not in (StudySessionStatus.PENDING, StudySessionStatus.CONFIRMED) or seconds_until_start <= 0:
        raise HTTPException(400, "Başlamış veya tamamlanmış etüt iptal edilemez.")
    if current_user.role != UserRole.MUDUR and seconds_until_start < hours * 3600:
        raise HTTPException(400, f"İptal için başlangıca en az {hours} saat kalmalı.")

    study_session.status = StudySessionStatus.CANCELLED
    
    recipients = [study_session.teacher_id] if current_user.id != study_session.teacher_id else []
    if study_session.student_id:
        if current_user.id != study_session.student_id:
            recipients.append(study_session.student_id)
    else:
        recipients.extend((await db.scalars(select(StudySessionStudent.student_id).where(
            StudySessionStudent.tenant_id == current_user.tenant_id,
            StudySessionStudent.session_id == session_id,
        ))).all())
    for recipient in recipients:
        await create_notification(
            db=db, tenant_id=current_user.tenant_id, user_id=recipient,
            title="Etüt İptal Edildi", message="Planlanmış bir etüt seansınız iptal edildi.",
            notification_type=NotificationType.SESSION_CANCELLED,
        )

    return await commit_session(db, study_session, current_user.tenant_id)


# ==========================================
# YOKLAMA VE RAPOR ENDPOINTLERİ
# ==========================================

@router.patch("/{session_id}/attendance", response_model=StudySessionOut)
async def take_attendance(
    session_id: uuid.UUID,
    payload: AttendanceUpdate,
    current_user: User = Depends(require_roles([UserRole.OGRETMEN])),
    db: AsyncSession = Depends(get_db_session),
) -> StudySessionOut:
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

    if current_user.is_deleted or study_session.teacher_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Sadece bu etüdü veren öğretmen yoklama alabilir.")
    
    if not study_session.student_id:
        raise HTTPException(400, "Grup etütlerinde öğrenci bazlı PUT kullanın.")
    if study_session.status != StudySessionStatus.CONFIRMED:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, 
            detail=f"Sadece onaylanmış (CONFIRMED) etütlerin yoklaması alınabilir. Mevcut durum: {study_session.status}"
        )
    
    if study_session.start_datetime > datetime.now(timezone.utc):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Henüz saati gelmemiş bir etüdün yoklaması alınamaz.")

    await require_available(db, current_user.tenant_id, [study_session], scheduling=False)
    study_session.status = payload.status
    study_session.attendance_status = attendance.LEGACY[payload.status]
    if study_session.attendance_status == "absent":
        await attendance.notify_absences(db, current_user.tenant_id, [(study_session.student_id, session_id)])
    return await commit_session(db, study_session, current_user.tenant_id)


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
            select(StudentParent).join(User, User.id == StudentParent.student_id).where(
                User.tenant_id == current_user.tenant_id, User.role == UserRole.OGRENCI,
                User.is_deleted.is_(False),
                StudentParent.tenant_id == current_user.tenant_id,
                StudentParent.is_deleted.is_(False),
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
        select(StudySession.id, StudySession.subject, StudySession.start_datetime, StudySession.status,
               StudySession.student_id, StudySession.attendance_status, StudySessionStudent.attendance_status)
        .select_from(StudySession).outerjoin(StudySessionStudent, attendance.member_join)
        .where(
            StudySession.tenant_id == current_user.tenant_id,
            attendance.participant_id == target_student_id,
            StudySession.is_deleted.is_(False),
            StudySession.status.in_([StudySessionStatus.CONFIRMED, StudySessionStatus.COMPLETED,
                                     StudySessionStatus.ABSENT]),
        )
    )
    if current_user.role == UserRole.OGRETMEN:
        stmt = stmt.where(StudySession.teacher_id == current_user.id)
    elif current_user.role == UserRole.OGRENCI_KOCU:
        stmt = stmt.where(StudySession.teacher_id == current_user.id, StudySession.is_coaching.is_(True))
    attended = absent = 0
    records = []
    stmt = stmt.order_by(StudySession.start_datetime.desc(), StudySession.id)
    for sid, subject, start, state, individual, single, group in await db.execute(stmt):
        mark = (single or attendance.LEGACY.get(state)) if individual else group
        if not mark:
            continue
        records.append(AttendanceHistoryItem(
            session_id=sid, subject=(subject or "").strip() or "Genel / Belirtilmemiş",
            start_datetime=start, status=mark,
        ))
        if mark in ("present", "late"):
            attended += 1
        elif mark == "absent":
            absent += 1

    total = attended + absent
    rate = (attended / total * 100) if total > 0 else 0.0
    
    return AttendanceReportOut(
        student_id=target_student_id,
        total_past_sessions=total,
        attended_count=attended,
        absent_count=absent,
        attendance_rate_percent=round(rate, 2), records=records,
    )


async def attendance_staff(
    actor: User = Depends(require_roles([UserRole.OGRETMEN, UserRole.MUDUR, UserRole.OGRENCI_KOCU])),
):
    if actor.is_deleted:
        raise HTTPException(403, "Aktif kullanıcı gerekli.")
    return actor


@router.get("/assignment-options")
async def assignment_options(actor: User = Depends(attendance_staff), db: AsyncSession = Depends(get_db_session)):
    return await study_assignment.options(db, actor)


@router.post("/assign", status_code=201)
async def assign_session(payload: StudyAssignment, actor: User = Depends(attendance_staff),
                         db: AsyncSession = Depends(get_db_session)):
    return await study_assignment.assign(db, actor, payload)


@router.get("/schedule")
async def study_schedule(
    actor: User = Depends(require_roles([UserRole.MUDUR, UserRole.OGRETMEN, UserRole.OGRENCI, UserRole.OGRENCI_KOCU])),
    db: AsyncSession = Depends(get_db_session),
):
    if actor.is_deleted:
        raise HTTPException(403, "Aktif kullanıcı gerekli.")
    return await study_assignment.schedule(db, actor)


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
