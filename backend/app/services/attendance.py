from datetime import date, datetime, time, timedelta, timezone
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import User, UserRole
from ..models.classroom import Classroom
from ..models.user import StudentProfile
from ..models.etut import (
    StudySession as Session, StudySessionStatus as State, StudySessionStudent as Member, member_join, participant_id,
)
from ..schemas.attendance import AttendanceItem, AttendanceRow
from .attendance_changes import Change, announce, correct, latest
from .study_calendar import ISTANBUL, conflicts, require_available, slot

LEGACY = {State.COMPLETED: "present", State.ABSENT: "absent"}


def roster_query(actor: User):
    if actor.is_deleted or actor.role not in (UserRole.MUDUR, UserRole.OGRETMEN, UserRole.OGRENCI_KOCU):
        raise HTTPException(403, "Yoklama yetkiniz yok.")
    query = (
        select(Session, Member, User.first_name, User.last_name, Classroom.name, StudentProfile.class_branch)
        .select_from(Session).outerjoin(Member, member_join)
        .join(User, and_(
            User.id == participant_id, User.tenant_id == Session.tenant_id,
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
        .order_by(Session.start_datetime, Session.id, User.last_name, User.id)
    )
    if actor.role == UserRole.OGRETMEN:
        query = query.where(Session.teacher_id == actor.id)
    elif actor.role == UserRole.OGRENCI_KOCU:
        query = query.where(Session.teacher_id == actor.id, Session.is_coaching.is_(True))
    return query


def serialize(row, now, corrections, reason=None):
    session, member, first, last, room, branch = row
    record = member or session
    return AttendanceRow(
        session_id=session.id, student_id=record.student_id,
        student_name=f"{first} {last}".strip(), classroom=room, class_branch=branch,
        subject=session.subject, start_datetime=session.start_datetime,
        end_datetime=session.end_datetime, editable=session.start_datetime <= now and not reason,
        blocked_reason=reason,
        status=member.attendance_status if member else session.attendance_status or LEGACY.get(session.status),
        note=record.attendance_note, correction=corrections.get((session.id, record.student_id, session.start_datetime)),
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
        if actor.role == UserRole.OGRENCI_KOCU:
            raise HTTPException(403, "Yalnız kendi görüşmelerinize erişebilirsiniz.")
        raise HTTPException(404, "Etüt bulunamadı.")
    now = datetime.now(timezone.utc)
    blocked = await conflicts(db, actor.tenant_id, {slot(row[0]) for row in rows}, scheduling=False)
    corrections = await latest(db, actor.tenant_id, "study", {row[0].id for row in rows})
    return [serialize(row, now, corrections, blocked.get(slot(row[0]))) for row in rows]


async def save(db: AsyncSession, actor: User, items: list[AttendanceItem]):
    marks = {(item.session_id, item.student_id): item for item in items}
    if len(marks) != len(items):
        raise HTTPException(422, "Aynı öğrencinin aynı etütte iki kaydı olamaz.")
    ids = {item.session_id for item in items}
    # Acquire locks first, then read all members with a fresh PostgreSQL snapshot.
    scope = roster_query(actor).where(Session.id.in_(ids))
    locked = await db.scalars(scope.with_only_columns(Session.id).with_for_update(of=Session))
    if set(locked) != ids:
        raise HTTPException(404, "Etüt bulunamadı.")
    rows = (await db.execute(scope)).all()
    lookup = {}
    for row in rows:
        session, member = row[:2]
        lookup[session.id, (member or session).student_id] = row
    if not marks.keys() <= lookup.keys():
        raise HTTPException(404, "Etüt veya öğrenci eşleşmesi bulunamadı.")
    now = datetime.now(timezone.utc)
    if any(s.start_datetime > now for s, *_ in rows):
        raise HTTPException(400, "Başlamamış etüt için yoklama alınamaz.")

    await require_available(db, actor.tenant_id, (row[0] for row in rows), scheduling=False)
    changes = []
    for key, item in marks.items():
        session, member = lookup[key][:2]
        record = member or session
        old = record.attendance_status or (None if member else LEGACY.get(session.status))
        change = Change("study", session.id, item.student_id, session.subject, session.start_datetime, session.end_datetime, old, item.status)
        correct(db, actor, change, item.reason, now)
        changes.append(change)
        record.attendance_status = item.status
        if "note" in item.model_fields_set:
            record.attendance_note = (item.note or "").strip() or None
    # Keep one session for payroll, while reports use each student's mark.
    by_session = {}
    for session, member, *_ in rows:
        by_session.setdefault(session, []).append((member or session).attendance_status)
    for session, statuses in by_session.items():
        if None in statuses:
            session.status = State.CONFIRMED
        elif any(mark in ("present", "late") for mark in statuses):
            session.status = State.COMPLETED
        else:
            session.status = State.ABSENT
    await db.flush()
    corrections = await latest(db, actor.tenant_id, "study", ids)
    result = [serialize(lookup[key], now, corrections) for key in marks]
    await announce(db, actor.tenant_id, changes)
    await db.commit()
    return result
