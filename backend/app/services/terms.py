"""The class of a student changes with the term, and some graduate, leave or pause.

Exams, marks and contracts belong to the student and are never touched here. What depends on the class, such as the list
of a lesson in the past, is read from the class the student was in at that time (see lesson_attendance.classes_of).
"""
from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import and_, func, select

from ..core.config import APP_TZ
from ..finance.models import Contract, Installment, InstallmentStatus
from ..models import StudentProfile, User, UserRole
from ..models.class_stay import ClassStay
from ..models.classroom import Classroom
from ..models.etut import StudySession as Session, StudySessionStatus as State, StudySessionStudent as Member
from . import enrolment
from .account_grants import close_sessions
from .attendance import member_join, participant_id
from .lesson_days import dated, overlapping
from .planning import full_name, in_class
from .security_events import note


async def end_stay(db, actor, student, profile, outcome, now):
    """Write down the class until now. The profile then holds the present one."""
    room = await db.scalar(select(Classroom).join(StudentProfile, in_class(student.tenant_id)).where(
        StudentProfile.tenant_id == student.tenant_id, StudentProfile.user_id == student.id, StudentProfile.is_deleted.is_(False)))
    db.add(ClassStay(tenant_id=student.tenant_id, student_id=student.id, classroom_id=room.id if room else None,
                     class_name=room.name if room else profile.class_branch, started_at=min(profile.class_since or student.created_at, now),
                     ended_at=now, outcome=outcome, actor_id=actor.id))
    profile.class_since = now


async def profile_of(db, student):
    profile = await db.scalar(select(StudentProfile).where(
        StudentProfile.tenant_id == student.tenant_id, StudentProfile.user_id == student.id))
    if profile is None:
        profile = StudentProfile(tenant_id=student.tenant_id, user_id=student.id)
        db.add(profile)
        await db.flush()
    return profile


async def close(db, actor, student, outcome):
    """The student cannot sign in any more. Only a pause does not start the period after which the data is erased."""
    now, profile = datetime.now(timezone.utc), await profile_of(db, student)
    if outcome == "left":
        await enrolment.left(db, actor, student)
    if student.is_active:
        await end_stay(db, actor, student, profile, outcome, now)
        student.is_active = False
        student.session_version += 1
        await close_sessions(db, student)
        note(db, actor, "account_closed", student.id)
    profile.standing = outcome
    student.left_at = None if outcome == "paused" else student.left_at or now


async def reopen(db, actor, student):
    profile = await profile_of(db, student)
    await enrolment.returned(db, actor, student)
    student.is_active, student.left_at = True, None
    student.session_version += 1
    profile.standing, profile.class_since = None, datetime.now(timezone.utc)
    note(db, actor, "account_opened", student.id)


def chosen(actor, ids):
    return select(User, StudentProfile).outerjoin(StudentProfile, and_(
        StudentProfile.tenant_id == User.tenant_id, StudentProfile.user_id == User.id, StudentProfile.is_deleted.is_(False),
    )).where(User.tenant_id == actor.tenant_id, User.id.in_(ids), User.role == UserRole.OGRENCI, User.is_deleted.is_(False)).order_by(User.id)


def upcoming(tenant, ids):
    """Studies and meetings of these students that are not over, as (student, session)."""
    return select(participant_id.label("student"), Session).select_from(Session).outerjoin(Member, member_join).where(
        Session.tenant_id == tenant, Session.is_deleted.is_(False), Session.status != State.CANCELLED,
        Session.end_datetime > datetime.now(timezone.utc), participant_id.in_(ids))


async def examine(db, actor, data, *, lock=False):
    """What the change means for each student, and why it is impossible for some."""
    tenant, ids = actor.tenant_id, data.student_ids
    if lock:  # Taken before anything is read, so that whoever waited here sees what the other manager has just saved.
        await db.execute(select(User.id).where(User.tenant_id == tenant, User.id.in_(ids)).order_by(User.id).with_for_update())
    people = (await db.execute(chosen(actor, ids))).all()
    if len(people) != len(ids):
        raise HTTPException(404, "Öğrenci bulunamadı. Listeyi yenileyin.")
    room, clashing = None, set()
    if data.classroom_id:
        room = await db.scalar(select(Classroom).where(
            Classroom.id == data.classroom_id, Classroom.tenant_id == tenant, Classroom.is_deleted.is_(False)))
        if room is None:
            raise HTTPException(404, "Derslik bulunamadı.")
        sessions = (await db.execute(upcoming(tenant, ids))).all()
        days = {session.start_datetime.astimezone(APP_TZ).date() for _, session in sessions}
        hours = [hour for hour in await dated(db, tenant, min(days), (max(days) - min(days)).days + 1) if hour.room_id == room.id] if days else []
        clashing = {student for student, session in sessions if overlapping(hours, session.start_datetime, session.end_datetime)}
    planned = dict((await db.execute(upcoming(tenant, ids).with_only_columns(participant_id, func.count()).group_by(participant_id))).all())
    owed = dict((await db.execute(select(Contract.student_id, func.sum(Installment.amount)).join(Installment, and_(
        Installment.contract_id == Contract.id, Installment.tenant_id == tenant)).where(
        Contract.tenant_id == tenant, Contract.student_id.in_(ids), Installment.status != InstallmentStatus.PAID).group_by(Contract.student_id))).all())

    def problem(student, profile):
        if student.erased_at:
            return "Verileri silindi. Yeniden kayıt için yeni hesap açın."
        if room and student.is_active and profile and profile.classroom_id == room.id:
            return "Zaten bu sınıfta."
        if not room and not student.is_active and profile and profile.standing == data.action:
            return "Bu işlem daha önce yapılmış."
        return "Planlı etüdü veya görüşmesi yeni sınıfının dersiyle çakışıyor. Önce onu taşıyın." if student.id in clashing else None

    return room, [(student, profile, problem(student, profile), owed.get(student.id, 0), planned.get(student.id, 0)) for student, profile in people]


async def preview(db, actor, data):
    room, rows = await examine(db, actor, data)
    members = None
    if room:
        members = set(await db.scalars(select(StudentProfile.user_id).join(Classroom, in_class(actor.tenant_id)).join(User, and_(
            User.id == StudentProfile.user_id, User.tenant_id == actor.tenant_id, User.is_active.is_(True), User.is_deleted.is_(False),
            User.role == UserRole.OGRENCI)).where(
            StudentProfile.tenant_id == actor.tenant_id, StudentProfile.is_deleted.is_(False), Classroom.id == room.id)))
        members = len(members | {student.id for student, _, wrong, *_ in rows if not wrong})
    return dict(classroom=room.name if room else None, capacity=room.capacity if room else None, members=members, rows=sorted((dict(
        student_id=student.id, name=full_name(student.first_name, student.last_name), class_name=profile.class_branch if profile else None,
        remaining=remaining, planned=planned, problem=wrong) for student, profile, wrong, remaining, planned in rows), key=lambda row: row["name"]))


async def apply(db, actor, data):
    """Everyone or nobody."""
    room, rows = await examine(db, actor, data, lock=True)
    for student, _, wrong, *_ in rows:
        if wrong:
            raise HTTPException(409, f"{full_name(student.first_name, student.last_name)}: {wrong}")
    for student, profile, *_ in rows:
        if not room:
            await close(db, actor, student, data.action)
            continue
        profile = profile or await profile_of(db, student)
        if student.is_active:
            await end_stay(db, actor, student, profile, "moved", datetime.now(timezone.utc))
        else:
            await reopen(db, actor, student)
        profile.classroom_id, profile.class_branch = room.id, room.name[:20].strip()
    return len(rows)


async def stays(db, actor, student_id):
    """Every class of the student, the present one first."""
    student = await enrolment.student_of(db, actor, student_id)
    profile = await db.scalar(select(StudentProfile).where(
        StudentProfile.tenant_id == actor.tenant_id, StudentProfile.user_id == student.id, StudentProfile.is_deleted.is_(False)))
    past = list(await db.scalars(select(ClassStay).where(
        ClassStay.tenant_id == actor.tenant_id, ClassStay.student_id == student.id).order_by(ClassStay.ended_at.desc())))
    now = [dict(class_name=profile.class_branch if profile else None, started_at=(profile and profile.class_since) or student.created_at,
                ended_at=None, outcome=None)] if student.is_active else []
    return now + [dict(class_name=stay.class_name, started_at=stay.started_at, ended_at=stay.ended_at, outcome=stay.outcome) for stay in past]
