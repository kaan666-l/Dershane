from datetime import date, datetime, time, timedelta, timezone
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import StudentParent, Tenant, User, UserRole
from ..schemas.institution import Rules
from .notification_service import notify
from ..models.classroom import Classroom
from ..models.user import StudentProfile
from ..models.etut import StudySession as Session, StudySessionStatus as State, StudySessionStudent as Member
from ..schemas.attendance import AttendanceItem, AttendanceRow
from .study_calendar import ISTANBUL, conflicts, require_available, slot

LEGACY = {State.COMPLETED: "present", State.ABSENT: "absent"}


member_join = and_(Session.tenant_id == Member.tenant_id, Session.id == Member.session_id,
                   Session.student_id.is_(None))
participant_id = func.coalesce(Session.student_id, Member.student_id)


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


def serialize(row, now, reason=None):
    session, member, first, last, room, branch = row
    record = member or session
    return AttendanceRow(
        session_id=session.id, student_id=record.student_id,
        student_name=f"{first} {last}".strip(), classroom=room, class_branch=branch,
        subject=session.subject, start_datetime=session.start_datetime,
        end_datetime=session.end_datetime, editable=session.start_datetime <= now and not reason,
        blocked_reason=reason,
        status=member.attendance_status if member else session.attendance_status or LEGACY.get(session.status),
        note=record.attendance_note,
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
    return [serialize(row, now, blocked.get(slot(row[0]))) for row in rows]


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
    absences = []
    for key, item in marks.items():
        session, member = lookup[key][:2]
        record = member or session
        old = record.attendance_status or (None if member else LEGACY.get(session.status))
        if item.status == "absent" and old != "absent":
            absences.append((item.student_id, session.id))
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
    result = [serialize(lookup[key], now) for key in marks]
    if absences:
        await notify_absences(db, actor.tenant_id, absences)
    await db.commit()
    return result


async def notify_absences(db, tenant_id, absences):
    tenant = await db.get(Tenant, tenant_id)
    if not tenant or not tenant.preferences.get("events", {}).get("absence", True):
        return
    threshold = Rules(**tenant.preferences.get("rules", {})).absences
    await db.flush()
    for student in sorted({s for s, _ in absences}):
        name = await db.scalar(select(User.first_name).where(
            User.id == student, User.tenant_id == tenant_id).with_for_update())
        parents = (await db.scalars(select(StudentParent.parent_id).join(
            User, User.id == StudentParent.parent_id).where(
            StudentParent.tenant_id == tenant_id, StudentParent.student_id == student,
            StudentParent.is_deleted.is_(False), User.tenant_id == tenant_id,
            User.is_active.is_(True), User.is_deleted.is_(False), User.role == UserRole.VELI))).all()
        sessions = [sid for s, sid in absences if s == student]
        for sid in sessions:
            await notify(db, tenant_id, "absence", parents, "Etüt yoklaması",
                         f"{name} yoklamada yok olarak işaretlendi.", reference=sid)
        count = await db.scalar(select(func.count()).select_from(Session).outerjoin(Member, member_join).where(
            Session.tenant_id == tenant_id, Session.is_deleted.is_(False), participant_id == student,
            Session.status.in_([State.CONFIRMED, State.COMPLETED, State.ABSENT]),
            (Member.attendance_status == "absent") | (
                Session.student_id.is_not(None) & ((Session.attendance_status == "absent") |
                (Session.attendance_status.is_(None) & (Session.status == State.ABSENT))))))
        if count - len(sessions) < threshold <= count:
            staff = await db.scalars(select(User.id).where(
                User.tenant_id == tenant_id, User.is_active.is_(True), User.is_deleted.is_(False),
                User.role.in_([UserRole.MUDUR, UserRole.REHBERLIKCI, UserRole.OGRENCI_KOCU])))
            await notify(db, tenant_id, "absence", staff, "Devamsızlık sınırına ulaşıldı",
                         f"{name} için {count} yok kaydı var.", reference=student)
