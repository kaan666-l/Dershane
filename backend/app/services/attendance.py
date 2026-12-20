from datetime import date, datetime, time, timedelta, timezone
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import User, UserRole
from ..models.classroom import Classroom
from ..models.user import StudentProfile
from ..models.etut import StudySession as Session, StudySessionStatus as State
from ..schemas.attendance import AttendanceItem, AttendanceRow

ISTANBUL = ZoneInfo("Europe/Istanbul")
LEGACY = {State.COMPLETED: "present", State.ABSENT: "absent"}


def roster_query(actor: User):
    if actor.is_deleted or actor.role not in (UserRole.MUDUR, UserRole.OGRETMEN):
        raise HTTPException(403, "Yoklama yetkiniz yok.")
    query = (
        select(Session, User.first_name, User.last_name, Classroom.name, StudentProfile.class_branch)
        .join(User, and_(
            User.id == Session.student_id, User.tenant_id == Session.tenant_id,
            User.role == UserRole.OGRENCI, User.is_deleted.is_(False),
        ))
        .outerjoin(StudentProfile, and_(
            StudentProfile.user_id == User.id, StudentProfile.tenant_id == Session.tenant_id,
            StudentProfile.is_deleted.is_(False),
        ))
        .outerjoin(Classroom, and_(
            Classroom.id == Session.classroom_id, Classroom.tenant_id == Session.tenant_id,
            Classroom.is_deleted.is_(False),
        ))
        .where(
            Session.tenant_id == actor.tenant_id, Session.is_deleted.is_(False),
            Session.status.in_([State.CONFIRMED, State.COMPLETED, State.ABSENT]),
        )
        .order_by(Session.start_datetime, Session.id)
    )
    if actor.role == UserRole.OGRETMEN:
        query = query.where(Session.teacher_id == actor.id)
    return query


def serialize(row, now):
    session, first, last, room, branch = row
    return AttendanceRow(
        session_id=session.id, student_id=session.student_id,
        student_name=f"{first} {last}".strip(), classroom=room, class_branch=branch,
        subject=session.subject, start_datetime=session.start_datetime,
        end_datetime=session.end_datetime, editable=session.start_datetime <= now,
        status=session.attendance_status or LEGACY.get(session.status),
        note=session.attendance_note,
    )


async def load(db: AsyncSession, actor: User, selection: date | UUID):
    query = roster_query(actor)
    if isinstance(selection, UUID):
        query = query.where(Session.id == selection)
    else:
        start = datetime.combine(selection, time.min, tzinfo=ISTANBUL)
        query = query.where(Session.start_datetime >= start,
                            Session.start_datetime < start + timedelta(days=1))
    rows = (await db.execute(query)).all()
    if not rows and isinstance(selection, UUID):
        raise HTTPException(404, "Etüt bulunamadı.")
    now = datetime.now(timezone.utc)
    return [serialize(row, now) for row in rows]


async def save(db: AsyncSession, actor: User, items: list[AttendanceItem]):
    marks = {item.session_id: item for item in items}
    if len(marks) != len(items):
        raise HTTPException(422, "Aynı etüt birden fazla kez gönderilemez.")
    query = roster_query(actor).where(Session.id.in_(marks.keys())).with_for_update(of=Session)
    rows = (await db.execute(query)).all()
    now = datetime.now(timezone.utc)
    if len(rows) != len(items) or any(
        marks[s.id].student_id != s.student_id for s, *_ in rows
    ):
        raise HTTPException(404, "Etüt veya öğrenci eşleşmesi bulunamadı.")
    if any(s.start_datetime > now for s, *_ in rows):
        raise HTTPException(400, "Başlamamış etüt için yoklama alınamaz.")

    for session, *_ in rows:
        item = marks[session.id]
        session.attendance_status = item.status
        if "note" in item.model_fields_set:
            session.attendance_note = (item.note or "").strip() or None
        session.status = State.COMPLETED if item.status in ("present", "late") else State.ABSENT
    result = [serialize(row, now) for row in rows]
    await db.commit()
    return result
