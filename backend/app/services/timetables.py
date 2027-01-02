"""The next weekly timetable is prepared as a draft, looked at, and begins on a chosen day.

The lessons that are in force stay untouched until that day. What was held before it stays in the calendar and in the rolls.
"""
from collections import defaultdict
from datetime import datetime, time, timedelta, timezone
from types import SimpleNamespace as Row
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import delete, or_, select
from sqlalchemy.exc import IntegrityError

from ..models import StudentParent, StudentProfile, User, UserRole
from ..models.classroom import Classroom
from ..models.etut import ClassSchedule as Lesson, StudySession as Session, StudySessionStatus as State, StudySessionStudent as Member
from ..models.lesson_change import LessonChange as Change
from ..models.timetable_draft import TimetableDraft as Draft
from ..schemas.timetable import DraftLesson
from .attendance import member_join, participant_id
from .lesson_days import at, expand, in_force, not_over
from .notification_service import notify
from .parent_rights import rights
from .planning import full_name, in_class
from .study_assignment import active_users
from .study_calendar import ISTANBUL

AHEAD = 365  # Days.
FIELDS = ("classroom_id", "teacher_id", "subject", "day_of_week", "start_time", "end_time")
DAYS = ("Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar")


def content(lesson):
    return tuple(getattr(lesson, field) for field in FIELDS)


def order(lesson):
    return lesson.day_of_week, lesson.start_time, lesson.classroom, lesson.subject


async def names(db, tenant):
    """Classes and teachers by id, also those who have left. Whoever can no longer teach is named in the preview."""
    rooms = {row.id: row for row in await db.execute(select(Classroom.id, Classroom.name, Classroom.is_deleted).where(Classroom.tenant_id == tenant))}
    staff = {key: Row(name=full_name(first, last), active=active) for key, first, last, active in await db.execute(
        select(User.id, User.first_name, User.last_name, User.is_active).where(User.tenant_id == tenant, User.role == UserRole.OGRETMEN))}
    return rooms, staff


def line(lesson, rooms, staff, **more):
    """A lesson with the names on it, whether it comes from the draft or from the timetable."""
    teacher = staff.get(lesson.teacher_id)
    return Row(**{field: getattr(lesson, field) for field in FIELDS}, lesson_id=getattr(lesson, "lesson_id", None) or getattr(lesson, "id", None),
               classroom=rooms[lesson.classroom_id].name, teacher=teacher.name if teacher else "Öğretmen değil", **more)


async def held(db, tenant, version=None):
    """The draft, locked when it is going to be written."""
    query = select(Draft).where(Draft.tenant_id == tenant)
    draft = await db.scalar(query if version is None else query.with_for_update().execution_options(populate_existing=True))
    if version is not None and draft is None:
        raise HTTPException(404, "Taslak bulunamadı. Sayfayı yenileyin.")
    if version is not None and draft.version != version:
        raise HTTPException(409, "Taslak bu arada değişti. Son hâlini görmek için sayfayı yenileyin.")
    return draft


def rows_of(draft):
    return [DraftLesson(**item) for item in draft.lessons]


async def show(db, tenant):
    draft = await held(db, tenant)
    if draft is None:
        return dict(draft=None)
    rooms, staff = await names(db, tenant)
    author = (await db.execute(select(User.first_name, User.last_name).where(User.tenant_id == tenant, User.id == draft.actor_id))).one()
    return dict(draft=dict(version=draft.version, updated_at=draft.updated_at, updated_by=full_name(*author),
                           lessons=[vars(row) for row in sorted((line(row, rooms, staff) for row in rows_of(draft)), key=order)]))


async def start(db, actor, copy_of):
    """A copy of the timetable that is or was in force in that week, or an empty one."""
    tenant = actor.tenant_id
    exists = HTTPException(409, "Zaten bir taslak var. Görmek için sayfayı yenileyin.")
    if await held(db, tenant):
        raise exists
    lessons = []
    if copy_of:
        monday = copy_of - timedelta(days=copy_of.weekday())
        lessons = [row for row in await db.scalars(select(Lesson).join(Classroom, Classroom.id == Lesson.classroom_id).where(
            Lesson.tenant_id == tenant, Classroom.tenant_id == tenant, Classroom.is_deleted.is_(False)))
            if in_force(row, monday + timedelta(days=row.day_of_week))]
        if not lessons:
            raise HTTPException(404, "Seçtiğiniz haftada ders yok. Başka bir hafta seçin veya boş taslakla başlayın.")
    db.add(Draft(tenant_id=tenant, actor_id=actor.id, updated_at=datetime.now(timezone.utc),
                 lessons=[stored(DraftLesson(lesson_id=row.id, **dict(zip(FIELDS, content(row))))) for row in lessons]))
    try:
        await db.flush()
    except IntegrityError as exc:  # Two managers began at the same moment.
        await db.rollback()
        raise exists from exc
    await db.commit()
    return await show(db, tenant)


def stored(lesson):
    return lesson.model_dump(mode="json")


async def write(db, actor, data):
    """Save the whole draft. Overlaps may stay while it is prepared, foreign or unknown ids may not."""
    tenant = actor.tenant_id
    draft = await held(db, tenant, data.version)
    rooms, staff = await names(db, tenant)
    before = rows_of(draft)  # A lesson may have left the timetable since it was copied, a teacher may have changed roles.
    copied = {row.lesson_id for row in data.lessons} - {None} - {row.lesson_id for row in before}
    known = set(await db.scalars(select(Lesson.id).where(Lesson.tenant_id == tenant, Lesson.id.in_(copied))))
    teachers = staff.keys() | {row.teacher_id for row in before}
    if any(row.classroom_id not in rooms or row.teacher_id not in teachers for row in data.lessons) or copied - known:
        raise HTTPException(404, "Öğretmen veya derslik bulunamadı. Sayfayı yenileyin.")
    draft.lessons, draft.version = [stored(row) for row in data.lessons], draft.version + 1
    draft.actor_id, draft.updated_at = actor.id, datetime.now(timezone.utc)
    await db.commit()
    return await show(db, tenant)


async def discard(db, tenant):
    if not await db.scalar(delete(Draft).where(Draft.tenant_id == tenant).returning(Draft.id)):
        raise HTTPException(404, "Taslak bulunamadı. Sayfayı yenileyin.")
    await db.commit()


def require_day(day):
    today = datetime.now(ISTANBUL).date()
    if not today < day <= today + timedelta(days=AHEAD):
        raise HTTPException(400, "Yeni program en erken yarın, en geç bir yıl içinde başlayabilir.")


def pair(draft, current, day):
    """What the draft does to the timetable of that day. The same lesson at the same hour stays, wherever it was copied from.

    `resumed` would have ended that day or later, after an earlier publication. `removed` and `changed` may also be lessons
    that have not begun yet.
    """
    left, by_content, waiting = {row.id: row for row in current}, defaultdict(list), []
    plan = Row(same=[], resumed=[], changed=[], added=[], removed=[])
    for row in current:
        by_content[content(row)].append(row)
    for lesson in draft:
        twin = next((row for row in by_content[content(lesson)] if row.id in left and (row.starts_on is None or row.starts_on <= day)), None)
        if twin:
            (plan.resumed if twin.ends_on else plan.same).append(left.pop(twin.id))
        else:
            waiting.append(lesson)
    left = {key: row for key, row in left.items() if row.ends_on != day}
    for lesson in waiting:
        if old := left.pop(lesson.lesson_id, None):
            plan.changed.append((old, lesson))
        else:
            plan.added.append(lesson)
    plan.removed = list(left.values())
    return plan


def clock(lesson):
    return f"{DAYS[lesson.day_of_week]} {lesson.start_time:%H:%M}"


def own_problems(draft, rooms, staff):
    """What is wrong inside the draft itself."""
    problems = []
    for row in draft:
        if rooms[row.classroom_id].is_deleted:
            problems.append(f"{clock(row)} {row.subject}: {rooms[row.classroom_id].name} sınıfı artık kayıtlı değil.")
        if row.teacher_id not in staff or not staff[row.teacher_id].active:
            problems.append(f"{clock(row)} {rooms[row.classroom_id].name} {row.subject}: dersin öğretmeni artık görevde değil.")
    ordered = sorted(draft, key=lambda row: (row.day_of_week, row.start_time))
    for index, row in enumerate(ordered):
        for other in ordered[index + 1:]:
            if other.day_of_week != row.day_of_week or other.start_time >= row.end_time:
                break
            if row.classroom_id == other.classroom_id:
                problems.append(f"{clock(other)} {rooms[row.classroom_id].name} sınıfının aynı saatte iki dersi var: {row.subject} ve {other.subject}.")
            elif row.teacher_id == other.teacher_id:
                problems.append(f"{clock(other)} {staff[row.teacher_id].name if row.teacher_id in staff else 'Öğretmen'} aynı saatte iki sınıfta: "
                                f"{rooms[row.classroom_id].name} ve {rooms[other.classroom_id].name}.")
    return problems


async def sessions_from(db, tenant, moment):
    """Coming studies and meetings with their students."""
    found = {}
    for session, student in await db.execute(select(Session, participant_id).select_from(Session).outerjoin(Member, member_join).where(
            Session.tenant_id == tenant, Session.is_deleted.is_(False), Session.status != State.CANCELLED, Session.end_datetime > moment)):
        found.setdefault(session.id, (session, set()))[1].add(student)
    return list(found.values())


async def class_members(db, tenant):
    """Every active student with the class."""
    return dict((await db.execute(select(StudentProfile.user_id, Classroom.id).select_from(StudentProfile).join(Classroom, in_class(tenant)).join(
        User, User.id == StudentProfile.user_id).where(
        StudentProfile.tenant_id == tenant, StudentProfile.is_deleted.is_(False), *active_users(tenant, UserRole.OGRENCI)))).all())


def copy(row, starts_on, ends_on=None, key=None):
    """A lesson with other days, for a look ahead. Nothing of it is stored."""
    return Row(id=key or row.id, starts_on=starts_on, ends_on=ends_on, **dict(zip(FIELDS, content(row))))


async def examine(db, tenant, draft, day):
    """What the draft changes from that day on, and everything that would be in two places."""
    lessons, moment = rows_of(draft), at(day, time.min)
    rooms, staff = await names(db, tenant)
    plan = pair(lessons, (await db.scalars(select(Lesson).where(Lesson.tenant_id == tenant, not_over(day - timedelta(days=1))))).all(), day)
    ending = {row.id for row in (*plan.removed, *(old for old, _ in plan.changed))}
    changes = (await db.scalars(select(Change).where(Change.tenant_id == tenant, or_(Change.day >= day, Change.start_datetime >= moment)))).all()
    dropped = [row for row in changes if row.lesson_id in ending and row.day >= day and (row.start_datetime is None or row.start_datetime >= moment)]
    kept = [row for row in changes if row not in dropped]
    problems = own_problems(lessons, rooms, staff)

    # The timetable as it will be: what stays, what is new, and the single hours that were moved out of an earlier week.
    fresh = [copy(row, day, key=uuid4()) for row in (*plan.added, *plan.resumed, *(new for _, new in plan.changed))]
    stays = [copy(row, row.starts_on) for row in plan.same]
    moved = await db.scalars(select(Lesson).where(Lesson.tenant_id == tenant, Lesson.id.in_({row.lesson_id for row in kept} - {row.id for row in stays})))
    ahead = [*stays, *fresh, *(copy(row, None, day) for row in moved)]
    sessions, members = await sessions_from(db, tenant, moment), await class_members(db, tenant)
    days = {session.start_datetime.astimezone(ISTANBUL).date() for session, _ in sessions} | {
        row.start_datetime.astimezone(ISTANBUL).date() for row in kept if row.start_datetime}
    hours = {one: expand(ahead, kept, one, 1) for one in sorted(days) if one >= day}
    new = {row.id for row in fresh}
    for one, found in hours.items():
        # Weekly lessons are compared above. Here one of the two was given to another teacher or moved on this day.
        for hour in (hour for hour in found if hour.state != "usual"):
            for other in found:
                if other.lesson_id in new and other.start < hour.end and other.end > hour.start and (
                        other.teacher_id == hour.teacher_id or other.room_id == hour.room_id):
                    problems.append(f"{one:%d.%m.%Y} {other.start:%H:%M} {rooms[other.room_id].name} {other.subject}: "
                                    f"o gün için değiştirilen {rooms[hour.room_id].name} {hour.subject} dersiyle çakışıyor.")
    for session, students in sorted(sessions, key=lambda item: item[0].start_datetime):
        places = {members.get(student) for student in students} | {session.classroom_id}
        for hour in hours.get(session.start_datetime.astimezone(ISTANBUL).date(), ()):
            if hour.lesson_id in new and hour.start < session.end_datetime and hour.end > session.start_datetime and (
                    hour.teacher_id == session.teacher_id or hour.room_id in places):
                problems.append(f"{session.start_datetime.astimezone(ISTANBUL):%d.%m.%Y %H:%M} {session.subject} etüdü veya görüşmesi, "
                                f"{rooms[hour.room_id].name} sınıfının {hour.subject} dersiyle çakışıyor.")
                break
    touched = [*plan.removed, *plan.added, *plan.resumed, *(row for both in plan.changed for row in both)]
    classes = {row.classroom_id for row in touched}
    return Row(**vars(plan), rooms=rooms, staff=staff, dropped=len(dropped), problems=problems,
               students={student for student, room in members.items() if room in classes},
               teachers={row.teacher_id for row in touched if row.teacher_id in staff and staff[row.teacher_id].active})


async def preview(db, tenant, day):
    require_day(day)
    draft = await held(db, tenant)
    if draft is None:
        raise HTTPException(404, "Taslak bulunamadı. Sayfayı yenileyin.")
    plan = await examine(db, tenant, draft, day)

    def lines(rows):
        return [vars(row) for row in sorted((line(row, plan.rooms, plan.staff) for row in rows), key=order)]

    return dict(version=draft.version, same=len(plan.same), added=lines([*plan.added, *plan.resumed]), removed=lines(plan.removed),
                changed=[dict(before=lines([old])[0], after=lines([new])[0]) for old, new in plan.changed], dropped=plan.dropped,
                problems=plan.problems, students=len(plan.students), teachers=len(plan.teachers))


async def publish(db, actor, data):
    """All of it or nothing. Everyone whose hours could be taken meanwhile is held, in the order of every booking."""
    tenant, day = actor.tenant_id, data.starts_on
    require_day(day)
    draft = await held(db, tenant, data.version)
    await db.execute(select(User.id).where(User.tenant_id == tenant, User.role == UserRole.OGRETMEN).order_by(User.id).with_for_update())
    await db.execute(select(Classroom.id).where(Classroom.tenant_id == tenant).order_by(Classroom.id).with_for_update())
    plan = await examine(db, tenant, draft, day)
    if plan.problems:
        more = len(plan.problems) - 1
        raise HTTPException(409, plan.problems[0] + (f" {more} sorun daha var, ön izlemeyi yeniden açın." if more else ""))
    if not (plan.changed or plan.added or plan.resumed or plan.removed):
        raise HTTPException(409, "Taslak şimdiki programla aynı. Yayınlanacak bir değişiklik yok.")
    await finish(db, tenant, [*plan.removed, *(old for old, _ in plan.changed)], day)
    for row in plan.resumed:
        row.ends_on = None
    db.add_all(Lesson(tenant_id=tenant, starts_on=day, **dict(zip(FIELDS, content(row)))) for row in (*plan.added, *(new for _, new in plan.changed)))
    await db.delete(draft)
    parents = set(await db.scalars(select(StudentParent.parent_id).join(User, User.id == StudentParent.parent_id).where(
        *rights(tenant), StudentParent.student_id.in_(plan.students), *active_users(tenant, UserRole.VELI))))
    await notify(db, tenant, "schedule", plan.students | plan.teachers | parents, "Yeni ders programı",
                 f"Yeni ders programı {day:%d.%m.%Y} tarihinde başlıyor. Derslerinizi programda o haftayı açarak görebilirsiniz.")
    await db.commit()
    return dict(starts_on=day, students=len(plan.students), teachers=len(plan.teachers))


def first_hour(lesson):
    """When this lesson was held for the first time, or will be."""
    begun = at(lesson.starts_on, time.min) if lesson.starts_on else lesson.created_at.astimezone(ISTANBUL)
    hour = at(begun.date() + timedelta(days=(lesson.day_of_week - begun.weekday()) % 7), lesson.start_time)
    return hour if hour >= begun else hour + timedelta(days=7)


async def finish(db, tenant, lessons, day):
    """These lessons are not in the timetable from that day on. What was held stays, a lesson that was never held is deleted."""
    ids = [row.id for row in lessons]
    await db.execute(delete(Change).where(Change.tenant_id == tenant, Change.lesson_id.in_(ids), Change.day >= day, or_(
        Change.start_datetime.is_(None), Change.start_datetime >= at(day, time.min))))
    moved = set(await db.scalars(select(Change.lesson_id).where(Change.tenant_id == tenant, Change.lesson_id.in_(ids))))
    for row in lessons:
        if row.starts_on and row.starts_on >= day or row.id not in moved and first_hour(row).date() >= day:
            await db.delete(row)
        else:
            row.ends_on = day


async def leave(db, lesson):
    """Take one lesson out of the timetable now. An hour that has already begun today is the last one."""
    now = datetime.now(ISTANBUL)
    begun = lesson.day_of_week == now.weekday() and lesson.start_time <= now.time()
    await finish(db, lesson.tenant_id, [lesson], now.date() + timedelta(days=int(begun)))
