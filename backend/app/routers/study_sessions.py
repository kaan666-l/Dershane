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
from typing import Annotated, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import SESSION
from ..dependencies import require_roles
from ..models import User, UserRole
from ..models.etut import StudySession, StudySessionStatus, StudySessionStudent
from ..schemas.responses import errors
from ..schemas.study import (
    AssignedSession, AssignmentOptions, AttendanceHistoryItem, AttendanceReportOut, AttendanceUpdate, CalendarView,
    MoveCheck, PendingSession, ScheduledSession, StudyAssignment, StudyMove, StudySessionCreate, StudySessionOut,
)

from ..services import attendance, attendance_changes, lesson_attendance, planning, study_assignment, study_waits
from ..services.staff_scope import limit, require_students
from ..services.study_calendar import require_available
from .parent import require_child
from ..schemas.attendance import AttendanceInput, AttendanceItem, AttendanceRow, MissingRoll
from ..services.notification_service import create_notification
from ..schemas.institution import Rules, preferences
from ..models.notification import NotificationType
router = APIRouter(prefix="/study-sessions", tags=["Study Sessions"], responses=errors(401, 403))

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


@router.post("/book", response_model=StudySessionOut, status_code=status.HTTP_201_CREATED,
             responses=errors(400, 404, 409, 422))
async def book_study_session(
    payload: StudySessionCreate,
    current_user: User = Depends(require_roles([UserRole.OGRENCI])),
    db: AsyncSession = SESSION,
) -> StudySessionOut:
    session = await study_assignment.book(db, current_user.tenant_id, current_user.id, payload)
    return await commit_session(db, session, current_user.tenant_id)


@router.get("/requests", response_model=list[PendingSession])
async def pending_requests(
    actor: User = Depends(require_roles([UserRole.OGRENCI_KOCU])),
    db: AsyncSession = SESSION,
):
    query = limit(study_assignment.pending_query(actor.tenant_id), actor, StudySession.student_id).order_by(StudySession.start_datetime)
    return (await db.execute(query)).mappings().all()


@router.get("/calendar", response_model=CalendarView)
async def study_calendar(
    start: date, days: int = Query(7, ge=1, le=42),
    actor: User = Depends(require_roles([UserRole.MUDUR])),
    db: AsyncSession = SESSION,
):
    """Müdürün takvimi: dersler, etütler, görüşmeler ve onay bekleyen talepler."""
    return await planning.calendar(db, actor.tenant_id, start, days)


@router.get("/{session_id}/move-check", response_model=MoveCheck, responses=errors(404))
async def check_study_session_move(
    session_id: uuid.UUID, target: Annotated[StudyMove, Query()],
    actor: User = Depends(require_roles([UserRole.MUDUR])),
    db: AsyncSession = SESSION,
):
    """Taşımadan önce çakışmayı gösterir. Salt okunurdur, kesin denetimi taşıma işlemi kilit altında yapar."""
    return await study_assignment.preview_move(db, actor, session_id, target)


@router.patch("/{session_id}/move", response_model=StudySessionOut, responses=errors(400, 404, 409, 422))
async def move_study_session(
    session_id: uuid.UUID, payload: StudyMove,
    actor: User = Depends(require_roles([UserRole.MUDUR])),
    db: AsyncSession = SESSION,
) -> StudySessionOut:
    """Müdür, başlamamış ve yoklaması alınmamış etüdün saatini değiştirir."""
    session = await study_assignment.move(db, actor, session_id, payload)
    await db.flush()
    await study_waits.advance(db, actor.tenant_id, session.teacher_id)  # Somebody may wait for the hour it left.
    return await commit_session(db, session, actor.tenant_id)


@router.patch("/{session_id}/approve", response_model=StudySessionOut, responses=errors(400, 404))
async def approve_study_session(
    session_id: uuid.UUID,
    current_user: User = Depends(require_roles([UserRole.OGRENCI_KOCU])),
    db: AsyncSession = SESSION,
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
    if study_session.student_id:
        await require_students(db, current_user, [study_session.student_id])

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


@router.delete("/{session_id}/cancel", response_model=StudySessionOut, responses=errors(400, 404))
async def cancel_study_session(
    session_id: uuid.UUID,
    current_user: User = Depends(require_roles([UserRole.OGRENCI, UserRole.OGRETMEN, UserRole.OGRENCI_KOCU, UserRole.MUDUR])),
    db: AsyncSession = SESSION,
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
    await db.flush()
    await study_waits.advance(db, current_user.tenant_id, study_session.teacher_id)

    return await commit_session(db, study_session, current_user.tenant_id)


# ==========================================
# YOKLAMA VE RAPOR ENDPOINTLERİ
# ==========================================

@router.patch("/{session_id}/attendance", response_model=StudySessionOut, responses=errors(400, 404))
async def take_attendance(
    session_id: uuid.UUID,
    payload: AttendanceUpdate,
    current_user: User = Depends(require_roles([UserRole.OGRETMEN])),
    db: AsyncSession = SESSION,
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
    await attendance_changes.announce(db, current_user.tenant_id, [attendance_changes.Change(
        "study", session_id, study_session.student_id, study_session.subject, study_session.start_datetime, study_session.end_datetime,
        None, study_session.attendance_status)])
    return await commit_session(db, study_session, current_user.tenant_id)


@router.get("/reports/attendance", response_model=AttendanceReportOut, responses=errors(400))
async def get_attendance_report(
    student_id: Optional[uuid.UUID] = None,
    current_user: User = Depends(require_roles([UserRole.MUDUR, UserRole.OGRENCI_KOCU, UserRole.OGRETMEN, UserRole.OGRENCI, UserRole.VELI])),
    db: AsyncSession = SESSION,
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
        
        await require_child(db, current_user, student_id)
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

    lessons = [] if current_user.role == UserRole.OGRENCI_KOCU else await lesson_attendance.history(
        db, current_user.tenant_id, target_student_id, current_user.id if current_user.role == UserRole.OGRETMEN else None)
    total = attended + absent
    rate = (attended / total * 100) if total > 0 else 0.0
    
    return AttendanceReportOut(
        student_id=target_student_id,
        total_past_sessions=total,
        attended_count=attended,
        absent_count=absent,
        attendance_rate_percent=round(rate, 2), records=records,
        lessons=[AttendanceHistoryItem(session_id=mark.id, subject=mark.subject, start_datetime=mark.start_datetime, status=mark.status)
                 for mark in lessons],
    )


async def attendance_staff(
    actor: User = Depends(require_roles([UserRole.OGRETMEN, UserRole.MUDUR, UserRole.OGRENCI_KOCU])),
):
    if actor.is_deleted:
        raise HTTPException(403, "Aktif kullanıcı gerekli.")
    return actor


@router.get("/assignment-options", response_model=AssignmentOptions)
async def assignment_options(actor: User = Depends(attendance_staff), db: AsyncSession = SESSION):
    return await study_assignment.options(db, actor)


@router.post("/assign", response_model=AssignedSession, status_code=201, responses=errors(400, 404, 409, 422))
async def assign_session(payload: StudyAssignment, actor: User = Depends(attendance_staff),
                         db: AsyncSession = SESSION):
    return await study_assignment.assign(db, actor, payload)


@router.get("/schedule", response_model=list[ScheduledSession])
async def study_schedule(
    actor: User = Depends(require_roles([UserRole.MUDUR, UserRole.OGRETMEN, UserRole.OGRENCI, UserRole.OGRENCI_KOCU])),
    db: AsyncSession = SESSION,
):
    if actor.is_deleted:
        raise HTTPException(403, "Aktif kullanıcı gerekli.")
    return await study_assignment.schedule(db, actor)


@router.get("/attendance", response_model=list[AttendanceRow])
async def daily_attendance(
    day: date, current_user: User = Depends(attendance_staff),
    db: AsyncSession = SESSION,
):
    return await attendance.load(db, current_user, day)


@router.put("/attendance", response_model=list[AttendanceRow], responses=errors(400, 404, 422))
async def save_daily_attendance(
    items: list[AttendanceItem] = Body(..., min_length=1, max_length=500),
    current_user: User = Depends(attendance_staff),
    db: AsyncSession = SESSION,
):
    return await attendance.save(db, current_user, items)


@router.get("/attendance/missing", response_model=list[MissingRoll])
async def missing_rolls(current_user: User = Depends(attendance_staff), db: AsyncSession = SESSION):
    """Finished lessons and sessions of the last 30 days that still wait for a mark."""
    return await lesson_attendance.missing(db, current_user)


@router.get("/{session_id}/attendance", response_model=list[AttendanceRow], responses=errors(404))
async def session_attendance(
    session_id: uuid.UUID, current_user: User = Depends(attendance_staff),
    db: AsyncSession = SESSION,
):
    return await attendance.load(db, current_user, session_id)


@router.put("/{session_id}/attendance", response_model=list[AttendanceRow], responses=errors(400, 404))
async def save_session_attendance(
    session_id: uuid.UUID, payload: AttendanceInput,
    current_user: User = Depends(attendance_staff),
    db: AsyncSession = SESSION,
):
    item = AttendanceItem(session_id=session_id, **payload.model_dump(exclude_unset=True))
    return await attendance.save(db, current_user, [item])
