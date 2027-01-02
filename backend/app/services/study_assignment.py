from datetime import datetime, time, timedelta
from types import SimpleNamespace

from fastapi import HTTPException
from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import aliased

from ..models import User, UserRole
from ..models.classroom import Classroom
from ..models.etut import StudySession as Session, StudySessionStudent as Member, StudySessionStatus as State
from ..models.study_wait import StudyWait as Wait
from ..models.user import StudentProfile
from ..schemas.study import StudyAssignment, StudySessionCreate
from .attendance import member_join, participant_id
from .staff_scope import advisers, limit, require_students
from .study_calendar import ISTANBUL, require_available, lesson_conflict

from ..schemas.institution import Rules, preferences
from ..models.notification import NotificationType
from .notification_service import create_notification, notify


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
        "students": (await db.execute(limit(students(tenant), actor, User.id).order_by(User.first_name, User.last_name))).mappings().all(),
        "rooms": (await db.execute(rooms.order_by(Classroom.name))).mappings().all(),
    }


async def validate_slot(db, tenant, payload, ids, *, coaching=False, moving=None, lock=True):
    """`moving` is the session being rescheduled. It never conflicts with itself.

    Every path that writes must keep `lock`. Only the read-only preview turns it off.
    """
    def guarded(query):
        # NO KEY UPDATE excludes other sessions and the FOR UPDATE of new lessons, leaves and availability.
        # It lets foreign key checks pass, so notifying a person or using their class never waits.
        return query.with_for_update(key_share=True) if lock else query

    rules = Rules(**(await preferences(db, tenant)).get("rules", {}))
    if payload.end_datetime is None:
        payload.end_datetime = payload.start_datetime + timedelta(minutes=rules.minutes)
    start, end = payload.start_datetime, payload.end_datetime
    local = start.astimezone(ISTANBUL)
    if local.date() != end.astimezone(ISTANBUL).date():
        raise HTTPException(422, "Başlangıç ve bitiş aynı gün olmalı.")
    # Both booking paths lock the same rows in a fixed order before checking overlaps.
    people = await db.execute(guarded(select(User.id, User.role).where(
        User.tenant_id == tenant, User.is_active.is_(True), User.is_deleted.is_(False),
        User.id.in_([payload.teacher_id, *ids]),
    ).order_by(User.id)))
    roles = dict(people.all())
    expected = UserRole.OGRENCI_KOCU if coaching else UserRole.OGRETMEN
    if roles.get(payload.teacher_id) != expected or any(roles.get(i) != UserRole.OGRENCI for i in ids):
        raise HTTPException(404, "Aktif öğretmen veya öğrenci bulunamadı.")
    conflicts = [Session.teacher_id == payload.teacher_id, participant_id.in_(ids)]
    if payload.classroom_id:
        capacity = await db.scalar(guarded(select(Classroom.capacity).where(
            Classroom.tenant_id == tenant, Classroom.id == payload.classroom_id,
            Classroom.is_deleted.is_(False))))
        if capacity is None:
            raise HTTPException(404, "Derslik bulunamadı.")
        if capacity < len(ids):
            raise HTTPException(409, "Derslik kapasitesi yetersiz.")
        conflicts.append(Session.classroom_id == payload.classroom_id)
    await require_available(db, tenant, [payload])
    rooms = set(await db.scalars(select(StudentProfile.classroom_id).where(
        StudentProfile.tenant_id == tenant, StudentProfile.user_id.in_(ids),
        StudentProfile.is_deleted.is_(False), StudentProfile.classroom_id.is_not(None))))
    if lock and rooms:
        # A new lesson locks only its teacher and room, so the students' own classes must be held too.
        # KEY SHARE makes that lesson wait but never blocks sessions of classmates. Order: people, room, classes.
        await db.execute(select(Classroom.id).where(
            Classroom.tenant_id == tenant, Classroom.id.in_(rooms), Classroom.is_deleted.is_(False),
        ).order_by(Classroom.id).with_for_update(read=True, key_share=True))
    if payload.classroom_id:
        rooms.add(payload.classroom_id)
    if await lesson_conflict(db, tenant, payload.teacher_id, start, end, rooms):
        raise HTTPException(400, "Ders programıyla çakışıyor.")
    scope = [Session.tenant_id == tenant, Session.is_deleted.is_(False), Session.status != State.CANCELLED]
    if moving:
        scope.append(Session.id != moving)
    if await db.scalar(select(Session.id).outerjoin(Member, member_join).where(
        *scope, Session.start_datetime < end, Session.end_datetime > start, or_(*conflicts)).limit(1)):
        raise HTTPException(400, "Öğretmen, öğrenci veya derslik bu saatte başka bir etütte.")
    if await db.scalar(select(Wait.id).where(
        Wait.tenant_id == tenant, Wait.teacher_id == payload.teacher_id, Wait.student_id.not_in(ids), Wait.outcome.is_(None),
        Wait.offered_until > datetime.now(ISTANBUL), Wait.start_datetime < end, Wait.end_datetime > start).limit(1)):
        raise HTTPException(409, "Bu saat bekleme listesindeki öğrenciye ayrıldı. Başka bir saat seçin.")
    monday = datetime.combine(local.date() - timedelta(days=local.weekday()), time.min, tzinfo=ISTANBUL)
    if await db.scalar(select(participant_id).select_from(Session).outerjoin(Member, member_join).where(
        *scope, participant_id.in_(ids), Session.start_datetime >= monday,
        Session.start_datetime < monday + timedelta(days=7),
    ).group_by(participant_id).having(func.count() >= rules.weekly).limit(1)):
        raise HTTPException(400, "Öğrencinin haftalık etüt kotası doldu.")


async def settle(db, tenant, session, ids):
    """Whoever has the hour now does not wait for it any longer, however the hour was given."""
    await db.execute(update(Wait).where(
        Wait.tenant_id == tenant, Wait.teacher_id == session.teacher_id, Wait.student_id.in_(ids), Wait.outcome.is_(None),
        Wait.start_datetime < session.end_datetime, Wait.end_datetime > session.start_datetime).values(outcome="taken"))


async def book(db, tenant, student_id, payload: StudySessionCreate):
    """Create a request that waits for a coach. The flushed row is returned, the caller commits."""
    if payload.start_datetime <= datetime.now(ISTANBUL):
        raise HTTPException(400, "Geçmiş bir tarihe/saate randevu alınamaz.")
    await validate_slot(db, tenant, payload, [student_id])
    session = Session(
        tenant_id=tenant, teacher_id=payload.teacher_id, student_id=student_id, classroom_id=payload.classroom_id,
        subject=payload.subject, notes=payload.notes, start_datetime=payload.start_datetime,
        end_datetime=payload.end_datetime, status=State.PENDING,
    )
    db.add(session)
    try:
        await db.flush()
    except IntegrityError as exc:
        raise HTTPException(400, "Bu zaman aralığı doldu. Lütfen farklı bir saat deneyin.") from exc
    await settle(db, tenant, session, [student_id])
    coaches = (await advisers(db, tenant, [student_id], [UserRole.OGRENCI_KOCU]))[student_id]
    for coach in coaches:
        await create_notification(db, tenant, coach, "Onay Bekleyen Yeni Etüt",
                                  "Yeni bir etüt talebi var. Etüt onayınızı bekliyor.", NotificationType.SESSION_BOOKED)
    # Koçu olmayan öğrencinin talebini kimse onaylayamaz. Müdür öğrenciyi bir koça verince talep o koça görünür.
    for manager in [] if coaches else (await db.scalars(select(User.id).where(*active_users(tenant, UserRole.MUDUR)))).all():
        await create_notification(db, tenant, manager, "Etüt talebi koç bekliyor",
                                  "Etüt isteyen bir öğrencinin sorumlu koçu yok. Öğretmenler sayfasında bir koçun "
                                  "sorumluluğuna ekleyin, talep o koçun onayına düşer.", NotificationType.SESSION_BOOKED)
    return session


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
    await require_students(db, actor, ids)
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
        await settle(db, tenant, session, ids)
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


async def find_session(db, tenant, session_id, *, lock):
    query = select(Session).where(
        Session.id == session_id, Session.tenant_id == tenant, Session.is_deleted.is_(False))
    session = await db.scalar(
        (query.with_for_update() if lock else query).execution_options(populate_existing=True))
    if not session:
        raise HTTPException(404, "Etüt bulunamadı.")
    return session


async def check_target(db, tenant, session, data, *, lock):
    """Rules shared by the move and its preview. Returns the students and the new interval, writes nothing."""
    if session.start_datetime != data.expected_start:
        raise HTTPException(409, "Etüdün saati siz ekrandayken değişti. Takvimi yenileyip tekrar deneyin.")
    now = datetime.now(ISTANBUL)
    if session.status not in (State.PENDING, State.CONFIRMED) or session.start_datetime <= now:
        raise HTTPException(409, "Başlamış, tamamlanmış veya iptal edilmiş etüdün saati değiştirilemez.")
    members = (await db.execute(select(Member.student_id, Member.attendance_status).where(
        Member.tenant_id == tenant, Member.session_id == session.id))).all()
    if session.attendance_status or any(mark for _, mark in members):
        raise HTTPException(409, "Yoklaması alınmış etüdün saati değiştirilemez.")
    start = data.start_datetime
    if start <= now:
        raise HTTPException(400, "Etüt geçmiş bir saate taşınamaz.")
    end = data.end_datetime or start + (session.end_datetime - session.start_datetime)
    if (start, end) == (session.start_datetime, session.end_datetime):
        raise HTTPException(400, "Etüt zaten bu saatte.")
    ids = [session.student_id] if session.student_id else [student for student, _ in members]
    target = SimpleNamespace(teacher_id=session.teacher_id, classroom_id=session.classroom_id,
                             start_datetime=start, end_datetime=end)
    await validate_slot(db, tenant, target, ids, coaching=session.is_coaching, moving=session.id, lock=lock)
    return ids, start, end


async def preview_move(db, actor, session_id, data):
    """Answer whether the move would pass right now. No lock, write, notification or audit record."""
    session = await find_session(db, actor.tenant_id, session_id, lock=False)
    try:
        await check_target(db, actor.tenant_id, session, data, lock=False)
    except HTTPException as exc:
        return {"available": False, "reason": exc.detail}
    return {"available": True, "reason": None}


async def move(db, actor, session_id, data):
    """Reschedule an upcoming session. The locked row is returned flushed, the caller commits."""
    tenant = actor.tenant_id
    session = await find_session(db, tenant, session_id, lock=True)
    ids, start, end = await check_target(db, tenant, session, data, lock=True)
    session.start_datetime, session.end_datetime = start, end
    # Onay bekleyen talebi öğretmen henüz görmez, yalnız öğrenciye haber verilir.
    recipients = set(ids) | ({session.teacher_id} if session.status == State.CONFIRMED else set())
    await notify(db, tenant, "session", recipients, "Görüşme saati değişti" if session.is_coaching else "Etüt saati değişti",
                 f"{session.subject} · Yeni saat {start.astimezone(ISTANBUL):%d.%m.%Y %H:%M}", reference=session.id)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(409, "Bu saat az önce doldu. Takvimi yenileyip başka bir saat seçin.") from exc
    return session


def pending_query(tenant):
    """Student requests that a coach can still approve."""
    teacher = aliased(User)
    return select(
        Session.id, Session.subject, Session.start_datetime, Session.end_datetime,
        (User.first_name + " " + User.last_name).label("student"),
        (teacher.first_name + " " + teacher.last_name).label("teacher"),
    ).select_from(Session).join(User, and_(
        User.id == Session.student_id, User.tenant_id == tenant, User.is_active, ~User.is_deleted,
    )).join(teacher, and_(
        teacher.id == Session.teacher_id, teacher.tenant_id == tenant, teacher.is_active, ~teacher.is_deleted,
    )).where(
        Session.tenant_id == tenant, ~Session.is_deleted, ~Session.is_coaching,
        Session.status == State.PENDING, Session.start_datetime > datetime.now(ISTANBUL),
    )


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
