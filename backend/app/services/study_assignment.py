from datetime import datetime, time, timedelta

from fastapi import HTTPException
from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import IntegrityError

from ..models import User, UserRole
from ..models.classroom import Classroom
from ..models.etut import StudySession as Session, StudySessionStudent as Member, StudySessionStatus as State
from ..models.user import StudentProfile
from ..schemas.study import StudyAssignment
from .attendance import member_join, participant_id
from .study_calendar import ISTANBUL, require_available, lesson_conflict

from ..schemas.institution import Rules, preferences
from ..models.notification import NotificationType
from .notification_service import notify


def active_users(tenant, role):
    return (User.tenant_id == tenant, User.role == role, User.is_active.is_(True), User.is_deleted.is_(False))


def students(tenant):
    return select(User.id, User.first_name, User.last_name, StudentProfile.classroom_id,
                  StudentProfile.class_branch).outerjoin(StudentProfile, and_(
        StudentProfile.user_id == User.id, StudentProfile.tenant_id == tenant,
        StudentProfile.is_deleted.is_(False),
    )).where(*active_users(tenant, UserRole.OGRENCI))


async def options(db, actor):
    tenant = actor.tenant_id
    staff_role = UserRole.OGRENCI_KOCU if actor.role == UserRole.OGRENCI_KOCU else UserRole.OGRETMEN
    teachers = select(User.id, User.first_name, User.last_name).where(*active_users(tenant, staff_role))
    if actor.role in (UserRole.OGRETMEN, UserRole.OGRENCI_KOCU):
        teachers = teachers.where(User.id == actor.id)
    rooms = select(Classroom.id, Classroom.name, Classroom.capacity).where(
        Classroom.tenant_id == tenant, Classroom.is_deleted.is_(False))
    return {
        "teachers": (await db.execute(teachers.order_by(User.first_name))).mappings().all(),
        "students": (await db.execute(students(tenant).order_by(User.first_name, User.last_name))).mappings().all(),
        "rooms": (await db.execute(rooms.order_by(Classroom.name))).mappings().all(),
    }


async def validate_slot(db, tenant, payload, ids, *, coaching=False):
    rules = Rules(**(await preferences(db, tenant)).get("rules", {}))
    if payload.end_datetime is None:
        payload.end_datetime = payload.start_datetime + timedelta(minutes=rules.minutes)
    start, end = payload.start_datetime, payload.end_datetime
    local = start.astimezone(ISTANBUL)
    if local.date() != end.astimezone(ISTANBUL).date():
        raise HTTPException(422, "Başlangıç ve bitiş aynı gün olmalı.")
    # Both booking paths lock the same rows in a fixed order before checking overlaps.
    people = await db.execute(select(User.id, User.role).where(
        User.tenant_id == tenant, User.is_active.is_(True), User.is_deleted.is_(False),
        User.id.in_([payload.teacher_id, *ids]),
    ).order_by(User.id).with_for_update())
    roles = dict(people.all())
    expected = UserRole.OGRENCI_KOCU if coaching else UserRole.OGRETMEN
    if roles.get(payload.teacher_id) != expected or any(roles.get(i) != UserRole.OGRENCI for i in ids):
        raise HTTPException(404, "Aktif öğretmen veya öğrenci bulunamadı.")
    conflicts = [Session.teacher_id == payload.teacher_id, participant_id.in_(ids)]
    if payload.classroom_id:
        capacity = await db.scalar(select(Classroom.capacity).where(
            Classroom.tenant_id == tenant, Classroom.id == payload.classroom_id,
            Classroom.is_deleted.is_(False)).with_for_update())
        if capacity is None:
            raise HTTPException(404, "Derslik bulunamadı.")
        if capacity < len(ids):
            raise HTTPException(409, "Derslik kapasitesi yetersiz.")
        conflicts.append(Session.classroom_id == payload.classroom_id)
    await require_available(db, tenant, [payload])
    rooms = set(await db.scalars(select(StudentProfile.classroom_id).where(
        StudentProfile.tenant_id == tenant, StudentProfile.user_id.in_(ids),
        StudentProfile.is_deleted.is_(False), StudentProfile.classroom_id.is_not(None))))
    if payload.classroom_id:
        rooms.add(payload.classroom_id)
    if await lesson_conflict(db, tenant, payload.teacher_id, start, end, rooms):
        raise HTTPException(400, "Ders programıyla çakışıyor.")
    scope = [Session.tenant_id == tenant, Session.is_deleted.is_(False), Session.status != State.CANCELLED]
    if await db.scalar(select(Session.id).outerjoin(Member, member_join).where(
        *scope, Session.start_datetime < end, Session.end_datetime > start, or_(*conflicts)).limit(1)):
        raise HTTPException(400, "Öğretmen, öğrenci veya derslik bu saatte başka bir etütte.")
    monday = datetime.combine(local.date() - timedelta(days=local.weekday()), time.min, tzinfo=ISTANBUL)
    if await db.scalar(select(participant_id).select_from(Session).outerjoin(Member, member_join).where(
        *scope, participant_id.in_(ids), Session.start_datetime >= monday,
        Session.start_datetime < monday + timedelta(days=7),
    ).group_by(participant_id).having(func.count() >= rules.weekly).limit(1)):
        raise HTTPException(400, "Öğrencinin haftalık etüt kotası doldu.")


async def assign(db, actor, payload: StudyAssignment):
    tenant = actor.tenant_id
    if actor.role in (UserRole.OGRETMEN, UserRole.OGRENCI_KOCU) and actor.id != payload.teacher_id:
        raise HTTPException(403, "Yalnızca kendi adınıza etüt atayabilirsiniz.")
    coaching = actor.role == UserRole.OGRENCI_KOCU
    if coaching and not payload.student_id:
        raise HTTPException(422, "Görüşme için tek öğrenci seçin.")
    ids = [payload.student_id] if payload.student_id else payload.student_ids
    if ids is None:
        query = students(tenant)
        if payload.target_classroom_id:
            query = query.join(Classroom, and_(
                Classroom.id == StudentProfile.classroom_id, Classroom.tenant_id == tenant,
                Classroom.is_deleted.is_(False),
            )).where(Classroom.id == payload.target_classroom_id)
        else:
            query = query.where(StudentProfile.class_branch == payload.class_branch)
        ids = (await db.scalars(query.order_by(User.id).limit(501))).all()
    if not ids or len(ids) > 500:
        raise HTTPException(422, "Sınıfta 1–500 aktif öğrenci olmalı.")
    await validate_slot(db, tenant, payload, ids, coaching=coaching)
    session = Session(
        is_coaching=coaching,
        tenant_id=tenant, teacher_id=payload.teacher_id, student_id=payload.student_id,
        group_member_id=None if payload.student_id else ids[0], classroom_id=payload.classroom_id,
        start_datetime=payload.start_datetime, end_datetime=payload.end_datetime,
        subject=payload.subject, notes=payload.notes, status=State.CONFIRMED,
    )
    db.add(session)
    try:
        await db.flush()
        if not payload.student_id:
            db.add_all(Member(tenant_id=tenant, session_id=session.id, student_id=i) for i in ids)
        recipients = set(ids) | ({session.teacher_id} - {actor.id})
        await notify(db, tenant, "session", recipients, "Görüşme planlandı" if coaching else "Etüt planlandı",
                     f"{session.subject} · {session.start_datetime.astimezone(ISTANBUL):%d.%m.%Y %H:%M}",
                     NotificationType.SESSION_APPROVED, session.id)
        result = {"id": session.id, "student_count": len(ids)}
        await db.commit()
        return result
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(409, "Atama kaydedilemedi. Saat ve katılımcıları kontrol edin.") from exc


async def schedule(db, actor):
    tenant = actor.tenant_id
    query = select(Session.id, Session.is_coaching, Session.subject, Session.notes, Session.start_datetime,
                   Session.end_datetime, Classroom.name.label("classroom_name")).outerjoin(
        Classroom, and_(Classroom.tenant_id == tenant, Classroom.id == Session.classroom_id,
                        Classroom.is_deleted.is_(False))
    ).where(Session.tenant_id == tenant, Session.is_deleted.is_(False),
            Session.status.in_([State.CONFIRMED, State.COMPLETED, State.ABSENT]))
    if actor.role in (UserRole.OGRETMEN, UserRole.OGRENCI_KOCU):
        query = query.where(Session.teacher_id == actor.id)
        if actor.role == UserRole.OGRENCI_KOCU:
            query = query.where(Session.is_coaching.is_(True))
    elif actor.role == UserRole.OGRENCI:
        query = query.outerjoin(Member, member_join).where(participant_id == actor.id)
    return (await db.execute(query.order_by(Session.start_datetime.desc()))).mappings().all()
