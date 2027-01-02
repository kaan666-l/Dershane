"""Which students a teacher, counsellor or coach may see. Managers see everyone.

A student becomes visible through the manager's own choice, through a class in the teacher's timetable,
or through a study session held with that person in the last 30 days or still ahead.
"""
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import and_, delete, func, or_, select, true, union, union_all

from ..core.config import APP_TZ
from ..models import StudentProfile, User, UserRole
from ..models.classroom import Classroom
from ..models.etut import (
    ClassSchedule as Lesson, StudySession as Session, StudySessionStatus as State, StudySessionStudent as Member,
    member_join, participant_id,
)
from ..models.staff_scope import StaffScope as Scope
from .lesson_days import valid_on

LIMITED = (UserRole.OGRETMEN, UserRole.REHBERLIKCI, UserRole.OGRENCI_KOCU)
SESSION_DAYS = 30


def today():
    return datetime.now(APP_TZ).date()


def links(tenant, *only):
    """Every (staff, student) pair of one institution. Each list and check below reads this single definition.

    Every join compares one column with one column. An OR between them makes the database scan all students once
    per lesson, which takes minutes right after a large import. Conditions in `only` narrow the students.
    """
    pupil = select(User.id, StudentProfile.classroom_id, StudentProfile.class_branch).outerjoin(StudentProfile, and_(
        StudentProfile.user_id == User.id, StudentProfile.tenant_id == tenant, StudentProfile.is_deleted.is_(False),
    )).where(User.tenant_id == tenant, User.role == UserRole.OGRENCI, User.is_deleted.is_(False), *only).cte("pupil")
    room = and_(Classroom.tenant_id == tenant, Classroom.is_deleted.is_(False))
    # A registered class and a typed class label with the same name are the same class.
    classes = union(
        select(Scope.staff_id.label("staff"), Classroom.id.label("room"), Classroom.name.label("name")).join(
            Classroom, and_(Classroom.id == Scope.classroom_id, room)).where(Scope.tenant_id == tenant),
        select(Lesson.teacher_id, Classroom.id, Classroom.name).join(
            Classroom, and_(Classroom.id == Lesson.classroom_id, room)).where(Lesson.tenant_id == tenant, valid_on(today())),
        select(Scope.staff_id, Scope.classroom_id, Scope.class_branch).where(
            Scope.tenant_id == tenant, Scope.class_branch.is_not(None)),
    ).cte("classes")
    met = select(Session.teacher_id, participant_id).select_from(Session).outerjoin(Member, member_join).where(
        participant_id.in_(select(pupil.c.id)),
        Session.tenant_id == tenant, Session.is_deleted.is_(False),
        Session.status.in_([State.CONFIRMED, State.COMPLETED, State.ABSENT]),
        Session.end_datetime > datetime.now(timezone.utc) - timedelta(days=SESSION_DAYS))
    return union_all(
        select(Scope.staff_id.label("staff"), pupil.c.id.label("student")).join(pupil, true()).where(
            Scope.tenant_id == tenant, Scope.everyone),
        select(Scope.staff_id, pupil.c.id).join(pupil, pupil.c.id == Scope.student_id).where(Scope.tenant_id == tenant),
        select(classes.c.staff, pupil.c.id).join(pupil, pupil.c.classroom_id == classes.c.room),
        select(classes.c.staff, pupil.c.id).join(pupil, pupil.c.class_branch == classes.c.name),
        met,
    ).subquery()


def once(query, name):
    """Compute the set a single time. Otherwise the database may repeat it for every row it is compared with."""
    return query.cte(name).prefix_with("MATERIALIZED")


def students_of(actor):
    pairs = links(actor.tenant_id)
    return select(once(select(pairs.c.student).where(pairs.c.staff == actor.id), "own_students").c.student)


async def advisers(db, tenant, students, roles=(UserRole.REHBERLIKCI, UserRole.OGRENCI_KOCU)):
    """Active counsellors and coaches of each student, for notifications. One query for any number of students."""
    pairs, result = links(tenant), defaultdict(set)
    rows = await db.execute(select(pairs.c.student, pairs.c.staff).join(User, User.id == pairs.c.staff).where(
        pairs.c.student.in_(students), User.tenant_id == tenant, User.role.in_(roles),
        User.is_active.is_(True), User.is_deleted.is_(False)))
    for student, person in rows:
        result[student].add(person)
    return result


def limit(query, actor, student):
    """Keep only the rows whose student column belongs to one of the actor's students."""
    return query if actor.role == UserRole.MUDUR else query.where(student.in_(students_of(actor)))


async def require_students(db, actor, ids):
    """A student outside the actor's responsibility gets the same answer as one that does not exist."""
    if actor.role != UserRole.MUDUR:
        pairs = links(actor.tenant_id)
        allowed = await db.scalars(select(pairs.c.student).where(pairs.c.staff == actor.id, pairs.c.student.in_(ids)))
        if not set(ids) <= set(allowed):
            raise HTTPException(404, "Öğrenci bulunamadı.")


async def require_class(db, teacher, classroom_id):
    """Teachers add lessons only to classes they already have. Otherwise a lesson would open any class to them."""
    lesson = select(Lesson.id).where(
        Lesson.tenant_id == teacher.tenant_id, Lesson.teacher_id == teacher.id, Lesson.classroom_id == classroom_id, valid_on(today()))
    name = select(Classroom.name).where(
        Classroom.tenant_id == teacher.tenant_id, Classroom.id == classroom_id).scalar_subquery()
    chosen = select(Scope.id).where(Scope.tenant_id == teacher.tenant_id, Scope.staff_id == teacher.id, or_(
        Scope.everyone, Scope.classroom_id == classroom_id, Scope.class_branch == name))
    if not await db.scalar(select(or_(lesson.exists(), chosen.exists()))):
        raise HTTPException(403, "Bu sınıf size atanmamış. Müdürünüzden sınıfı size atamasını isteyin.")


def summary(tenant):
    """Per staff member: the number of active students they see, and whether the whole institution was chosen."""
    pairs = links(tenant, User.is_active.is_(True))
    counted = once(select(pairs.c.staff, func.count(pairs.c.student.distinct()).label("students")).group_by(pairs.c.staff), "counted")
    everyone = select(Scope.id).where(
        Scope.tenant_id == tenant, Scope.staff_id == User.id, Scope.everyone).correlate(User).exists()
    return counted, everyone


async def staff_member(db, tenant, staff_id, *, lock=False):
    query = select(User).where(User.id == staff_id, User.tenant_id == tenant, User.is_deleted.is_(False))
    person = await db.scalar(query.with_for_update() if lock else query)
    if not person:
        raise HTTPException(404, "Kullanıcı bulunamadı.")
    if person.role not in LIMITED:
        raise HTTPException(409, "Sorumluluk yalnız öğretmen, rehberlik ve koç hesaplarına verilir.")
    return person


async def read(db, tenant, staff_id):
    await staff_member(db, tenant, staff_id)
    rows = (await db.scalars(select(Scope).where(Scope.tenant_id == tenant, Scope.staff_id == staff_id))).all()
    lessons = await db.scalars(select(Classroom.name).join(Lesson, Lesson.classroom_id == Classroom.id).where(
        Lesson.tenant_id == tenant, Lesson.teacher_id == staff_id, valid_on(today()), Classroom.tenant_id == tenant,
        Classroom.is_deleted.is_(False)).distinct().order_by(Classroom.name))
    return dict(everyone=any(row.everyone for row in rows), lessons=lessons.all(),
                classroom_ids=[row.classroom_id for row in rows if row.classroom_id],
                class_branches=sorted(row.class_branch for row in rows if row.class_branch),
                student_ids=[row.student_id for row in rows if row.student_id])


async def clear(db, tenant, staff_id):
    await db.execute(delete(Scope).where(Scope.tenant_id == tenant, Scope.staff_id == staff_id))


async def replace(db, tenant, staff_id, data):
    # The lock makes two managers' saves follow each other, and keeps a role change from slipping in between.
    await staff_member(db, tenant, staff_id, lock=True)
    rooms, pupils = set(), set()
    if not data.everyone:
        rooms = set(await db.scalars(select(Classroom.id).where(
            Classroom.tenant_id == tenant, Classroom.is_deleted.is_(False), Classroom.id.in_(data.classroom_ids))))
        pupils = set(await db.scalars(select(User.id).where(
            User.tenant_id == tenant, User.role == UserRole.OGRENCI, User.is_deleted.is_(False),
            User.id.in_(data.student_ids))))
        if rooms != data.classroom_ids or pupils != data.student_ids:
            raise HTTPException(404, "Seçilen sınıf veya öğrenci artık kayıtlı değil. Listeyi yenileyin.")
    targets = [dict(everyone=True)] if data.everyone else [
        *(dict(classroom_id=room) for room in rooms), *(dict(class_branch=name) for name in data.class_branches),
        *(dict(student_id=pupil) for pupil in pupils)]
    await clear(db, tenant, staff_id)
    db.add_all(Scope(tenant_id=tenant, staff_id=staff_id, **target) for target in targets)
    await db.flush()
    result = await read(db, tenant, staff_id)
    await db.commit()
    return result
