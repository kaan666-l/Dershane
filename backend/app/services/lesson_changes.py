"""Changes of a single lesson hour: another teacher, another time, or no lesson. The weekly timetable stays as it is."""
from collections import Counter
from datetime import datetime, time, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import or_, select

from ..models import StudentParent, StudentProfile, TeacherProfile, User, UserRole
from ..models.classroom import Classroom
from ..models.etut import ClassSchedule as Lesson, StudySession as Session, StudySessionStatus as State, StudySessionStudent as Member
from ..models.lesson_attendance import LessonMark as Mark
from ..models.lesson_change import LessonChange as Change
from ..schemas.institution import Hours, preferences
from .attendance import member_join, participant_id
from .lesson_attendance import hold
from .lesson_days import at, dated, in_force, not_over, overlapping, valid_on
from .notification_service import notify
from .parent_rights import rights
from .planning import day_notes, full_name, in_class
from .study_assignment import active_users
from .study_calendar import ISTANBUL, calendar_data, conflict

BACK, AHEAD = 30, 180      # Days. The roll of an hour can be taken for 30 days.
AFFECTED = 60              # Days in which the hours of an absent teacher are looked for.
SEARCH, OFFERED, A_DAY = 21, 12, 2
STEP = timedelta(minutes=15)


def midnight(day):
    return at(day, time.min)


async def with_closures(db, tenant, first, days, *, gone=False):
    """The dated hours with what closes them: a holiday, or the leave of whoever gives the lesson now."""
    hours = await dated(db, tenant, first, days, gone=gone)
    _, closed, leaves = await calendar_data(
        db, tenant, {hour.teacher_id for hour in hours}, midnight(first), midnight(first + timedelta(days=days)))
    for hour in hours:
        hour.holiday = None if hour.state in ("cancelled", "left") else conflict(hour.start, hour.end, closed, [])
        hour.blocked = hour.holiday or (None if hour.state in ("cancelled", "left") else conflict(hour.start, hour.end, leaves[hour.teacher_id], []))
    return hours, closed


def shown(hour, *, manager):
    return dict(
        id=f"{hour.id}:{hour.origin}", lesson_id=hour.lesson_id, origin=hour.origin, day=hour.day, start_datetime=hour.start, end_datetime=hour.end,
        subject=hour.subject, classroom_id=hour.room_id, classroom=hour.room, teacher_id=hour.teacher_id, teacher=hour.teacher, state=hour.state,
        blocked=hour.blocked, usual_teacher=hour.usual_teacher if manager else None, usual_start=hour.usual_start if manager else None)


async def week(db, actor, day, room=None):
    """One week as it will take place. Everyone but the manager sees only the last version of an hour."""
    first, manager = day - timedelta(days=day.weekday()), actor.role == UserRole.MUDUR
    hours, closed = await with_closures(db, actor.tenant_id, first, 7, gone=True)
    if not manager:
        hours = [hour for hour in hours if hour.state != "left" and (
            hour.teacher_id == actor.id if actor.role == UserRole.OGRETMEN else hour.room_id == room)]
    return dict(first=first, hours=[shown(hour, manager=manager) for hour in hours], notes=day_notes(first, 7, closed))


async def affected(db, tenant):
    """Coming lessons, studies and meetings that fall into a leave and still wait for a decision."""
    now = datetime.now(ISTANBUL)
    until = now + timedelta(days=AFFECTED)
    hours, _ = await with_closures(db, tenant, now.date(), AFFECTED)
    sessions = (await db.execute(select(Session, User.first_name, User.last_name).join(User, User.id == Session.teacher_id).where(
        Session.tenant_id == tenant, User.tenant_id == tenant, Session.is_deleted.is_(False),
        Session.status.in_([State.PENDING, State.CONFIRMED]), Session.start_datetime > now, Session.start_datetime < until,
    ).order_by(Session.start_datetime, Session.id))).all()
    _, _, leaves = await calendar_data(db, tenant, {session.teacher_id for session, *_ in sessions}, now, until + timedelta(days=1))
    return dict(
        lessons=[shown(hour, manager=True) for hour in hours if hour.blocked and not hour.holiday and hour.end > now],
        studies=[dict(id=session.id, start_datetime=session.start_datetime, end_datetime=session.end_datetime, subject=session.subject,
                      teacher=full_name(*name)) for session, *name in sessions
                 if any(left < session.end_datetime and right > session.start_datetime for left, right, _ in leaves[session.teacher_id])])


async def hour_of(db, tenant, lesson_id, origin):
    """The lesson and the change of that day, if there is one."""
    lesson = await db.scalar(select(Lesson).where(Lesson.tenant_id == tenant, Lesson.id == lesson_id))
    if lesson is None or not in_force(lesson, origin):
        raise HTTPException(404, "Ders bulunamadı. Sayfayı yenileyin.")
    return lesson, await db.scalar(select(Change).where(Change.tenant_id == tenant, Change.lesson_id == lesson_id, Change.day == origin))


def present(lesson, row, origin):
    """(teacher, start, end) of the hour now. A cancelled hour counts with its usual time."""
    if row and row.start_datetime:
        return row.teacher_id, row.start_datetime.astimezone(ISTANBUL), row.end_datetime.astimezone(ISTANBUL)
    return lesson.teacher_id, at(origin, lesson.start_time), at(origin, lesson.end_time)


async def others(db, tenant, lesson, origin, first, days):
    return [hour for hour in await dated(db, tenant, first, days) if (hour.lesson_id, hour.origin) != (lesson.id, origin)]


async def members(db, tenant, room):
    return set(await db.scalars(select(User.id).select_from(StudentProfile).join(Classroom, in_class(tenant)).join(
        User, User.id == StudentProfile.user_id).where(
        StudentProfile.tenant_id == tenant, StudentProfile.is_deleted.is_(False), Classroom.id == room, *active_users(tenant, UserRole.OGRENCI))))


async def sessions_of(db, tenant, start, end, *conditions):
    """Studies and meetings in this time, one row for each student."""
    return (await db.execute(select(
        Session.id, Session.teacher_id, Session.classroom_id, participant_id.label("student"), Session.start_datetime.label("start"),
        Session.end_datetime.label("end")).select_from(Session).outerjoin(Member, member_join).where(
        Session.tenant_id == tenant, Session.is_deleted.is_(False), Session.status != State.CANCELLED,
        Session.start_datetime < end, Session.end_datetime > start, or_(*conditions)))).all()


async def options(db, tenant, lesson_id, origin, teacher_id=None):
    """Teachers who are free at the hour, and times at which the teacher and the whole class are free."""
    lesson, row = await hour_of(db, tenant, lesson_id, origin)
    teacher, start, end = present(lesson, row, origin)
    names = {person: full_name(*name) for person, *name in await db.execute(
        select(User.id, User.first_name, User.last_name).where(*active_users(tenant, UserRole.OGRETMEN)))}
    if teacher_id and teacher_id not in names:
        raise HTTPException(404, "Öğretmen bulunamadı.")
    _, closed, leaves = await calendar_data(db, tenant, set(names), start, end)
    holiday = conflict(start, end, closed, [])
    return dict(
        closed=holiday, teachers=[] if holiday else await free_teachers(db, tenant, lesson, origin, teacher, start, end, names, leaves),
        slots=await free_slots(db, tenant, lesson, origin, teacher_id or teacher, end - start))


async def free_teachers(db, tenant, lesson, origin, teacher, start, end, names, leaves):
    """Whoever teaches the same subject comes first, then whoever knows the class, then the lightest day."""
    day = start.date()
    hours = await others(db, tenant, lesson, origin, day, 1)
    sessions = {(row.id, row.teacher_id, row.start, row.end) for row in await sessions_of(
        db, tenant, midnight(day), midnight(day + timedelta(days=1)), Session.teacher_id.in_(names))}
    branches = dict((await db.execute(select(TeacherProfile.user_id, TeacherProfile.branch).where(
        TeacherProfile.tenant_id == tenant, TeacherProfile.is_deleted.is_(False)))).all())
    weekly = (await db.scalars(select(Lesson).where(Lesson.tenant_id == tenant, valid_on(day)))).all()
    subject = lesson.subject.casefold()
    subjects = {(row.teacher_id, row.subject.casefold()) for row in weekly} | {(key, (value or "").casefold()) for key, value in branches.items()}
    classes = {(row.teacher_id, row.classroom_id) for row in weekly}
    load = Counter(hour.teacher_id for hour in hours) + Counter(person for _, person, *_ in sessions)
    away = {hour.teacher_id for hour in overlapping(hours, start, end)} | {
        person for _, person, left, right in sessions if left < end and right > start}
    free = [dict(id=key, name=name, branch=branches.get(key), hours=load[key], same_subject=(key, subject) in subjects,
                 knows_class=(key, lesson.classroom_id) in classes)
            for key, name in names.items() if key != teacher and key not in away and not leaves[key]]
    return sorted(free, key=lambda person: (not person["same_subject"], not person["knows_class"], person["hours"], person["name"]))


async def working_hours(db, tenant, lesson):
    """The hours of the institution. Until they are entered, the days and the hours of its own timetable are used."""
    prefs = await preferences(db, tenant)
    if "hours" in prefs:
        return Hours(**prefs["hours"])
    weekly = (await db.execute(select(Lesson.day_of_week, Lesson.start_time, Lesson.end_time).where(
        Lesson.tenant_id == tenant, not_over(datetime.now(ISTANBUL).date())))).all() or [lesson]
    return Hours(days=sorted({row.day_of_week for row in weekly}), start=f"{min(row.start_time for row in weekly):%H:%M}",
                 end=f"{max(row.end_time for row in weekly):%H:%M}")


async def free_slots(db, tenant, lesson, origin, teacher, length):
    """Up to two times a day, as close to the other lessons of the class as possible, so that the class does not wait."""
    now = datetime.now(ISTANBUL)
    first = max(now.date(), origin)
    begin, finish = midnight(first), midnight(first + timedelta(days=SEARCH))
    hours = await others(db, tenant, lesson, origin, first, SEARCH)
    pupils = await members(db, tenant, lesson.classroom_id)
    sessions = await sessions_of(db, tenant, begin, finish, Session.teacher_id == teacher, Session.classroom_id == lesson.classroom_id,
                                 participant_id.in_(pupils))
    busy = {(hour.start, hour.end) for hour in hours if teacher == hour.teacher_id or lesson.classroom_id == hour.room_id}
    busy |= {(row.start, row.end) for row in sessions}
    _, closed, leaves = await calendar_data(db, tenant, {teacher}, begin, finish)
    rule, found = await working_hours(db, tenant, lesson), []
    for day in (first + timedelta(days=offset) for offset in range(SEARCH)):
        near = [hour for hour in hours if hour.room_id == lesson.classroom_id and hour.day == day]
        start, last, free = at(day, time.fromisoformat(rule.start)), at(day, time.fromisoformat(rule.end)), []
        while start + length <= last:
            end = start + length
            if start > now and not any(left < end and right > start for left, right in busy) and not conflict(
                    start, end, closed + leaves[teacher], [], rule):
                free.append((min((max(hour.start - end, start - hour.end) for hour in near), default=timedelta()), start))
            start += STEP
        chosen = []
        for _, start in sorted(free):
            if len(chosen) < A_DAY and all(abs(start - other) >= length for other in chosen):
                chosen.append(start)
        found += [dict(start_datetime=start, end_datetime=start + length, with_class=bool(near)) for start in sorted(chosen)]
        if len(found) >= OFFERED:
            break
    return found[:OFFERED]


async def require_open(db, tenant, teacher, start, end, *, moved):
    """A holiday, a leave, or for a new time the opening hours."""
    rule = Hours(**(await preferences(db, tenant)).get("hours", {})) if moved else None
    _, closed, leaves = await calendar_data(db, tenant, {teacher}, start, end)
    if start.date() != end.date():
        raise HTTPException(409, "Ders aynı gün içinde başlayıp bitmeli.")
    if reason := conflict(start, end, closed + leaves[teacher], [], rule):
        raise HTTPException(409, reason)


async def require_free(db, tenant, lesson, origin, teacher, start, end, *, moved):
    """Nobody may be in two places: the teacher, and for a new time also the class, its room and its students."""
    for hour in overlapping(await others(db, tenant, lesson, origin, start.date(), 1), start, end):
        if hour.teacher_id == teacher:
            raise HTTPException(409, f"{hour.teacher} bu saatte {hour.room} sınıfında {hour.subject} dersinde.")
        if hour.room_id == lesson.classroom_id:
            raise HTTPException(409, f"Sınıfın bu saatte {hour.subject} dersi var.")
    place = [Session.classroom_id == lesson.classroom_id, participant_id.in_(await members(db, tenant, lesson.classroom_id))] if moved else []
    sessions = await sessions_of(db, tenant, start, end, Session.teacher_id == teacher, *place)
    if any(row.teacher_id == teacher for row in sessions):
        raise HTTPException(409, "Öğretmenin bu saatte etüdü veya görüşmesi var.")
    if any(row.classroom_id == lesson.classroom_id for row in sessions):
        raise HTTPException(409, "Derslikte bu saatte etüt var.")
    if sessions:
        raise HTTPException(409, f"Sınıftan {len({row.student for row in sessions})} öğrencinin bu saatte etüdü veya görüşmesi var.")


async def reserve(db, tenant, lesson_id, origin, teacher=None):
    """Hold everyone whom the change concerns, in the order of every booking: people, the class, the lesson. Then read.

    What another manager saved while this request waited is seen, and a roll that is being taken is finished first.
    """
    lesson = (await db.execute(select(Lesson.teacher_id, Lesson.classroom_id).where(Lesson.tenant_id == tenant, Lesson.id == lesson_id))).one_or_none()
    if lesson is None:
        raise HTTPException(404, "Ders bulunamadı. Sayfayı yenileyin.")
    await db.execute(select(User.id).where(User.tenant_id == tenant, User.id.in_({lesson.teacher_id, teacher} - {None})).order_by(User.id).with_for_update())
    await db.execute(select(Classroom.id).where(Classroom.tenant_id == tenant, Classroom.id == lesson.classroom_id).with_for_update())
    await db.execute(select(Lesson.id).where(Lesson.tenant_id == tenant, Lesson.id == lesson_id).with_for_update())
    lesson, row = await hour_of(db, tenant, lesson_id, origin)
    _, start, _ = present(lesson, row, origin)
    key = row.id if row and start.date() != origin else lesson.id
    await hold(db, {f"{key}:{start.date()}"})
    if await db.scalar(select(Mark.id).where(Mark.tenant_id == tenant, Mark.lesson_id == key, Mark.start_datetime == start).limit(1)):
        raise HTTPException(409, "Bu dersin yoklaması alınmış. Yapılmış ders değiştirilemez.")
    return lesson, row


def require_range(day, text):
    today = datetime.now(ISTANBUL).date()
    if not today - timedelta(days=BACK) <= day <= today + timedelta(days=AHEAD):
        raise HTTPException(400, f"{text} en çok {BACK} gün önce veya {AHEAD} gün sonra olabilir.")


async def change(db, actor, lesson_id, origin, data):
    tenant = actor.tenant_id
    require_range(origin, "Değiştirilen ders")
    lesson, row = await reserve(db, tenant, lesson_id, origin, data.teacher_id)
    before, cancelled = present(lesson, row, origin), bool(row and row.start_datetime is None)
    if data.action == "cancel":
        after = None, None, None
    else:
        start = data.start_datetime.astimezone(ISTANBUL).replace(second=0, microsecond=0) if data.start_datetime else before[1]
        after = data.teacher_id or before[0], start, start + (before[2] - before[1])
        moved = cancelled or start != before[1]
        require_range(start.date(), "Yeni gün")
        if after[0] != lesson.teacher_id and not await db.scalar(select(User.id).where(User.id == after[0], *active_users(tenant, UserRole.OGRETMEN))):
            raise HTTPException(404, "Öğretmen bulunamadı.")
        await require_open(db, tenant, *after, moved=moved)
        await require_free(db, tenant, lesson, origin, *after, moved=moved)
    if after == (before if not cancelled else (None, None, None)):
        raise HTTPException(409, "Ders zaten bu durumda.")
    await save(db, actor, lesson, row, origin, before, after)


async def restore(db, actor, lesson_id, origin):
    """The hour takes place as the weekly timetable says. A leave may still close it, as it did before the change."""
    lesson, row = await reserve(db, actor.tenant_id, lesson_id, origin)
    if row is None:
        raise HTTPException(409, "Bu ders zaten programdaki gibi.")
    usual, before = present(lesson, None, origin), present(lesson, row, origin)
    await require_free(db, actor.tenant_id, lesson, origin, *usual, moved=row.start_datetime is None or before[1] != usual[1])
    await save(db, actor, lesson, row, origin, before, usual)


async def save(db, actor, lesson, row, origin, before, after):
    if after == present(lesson, None, origin):
        if row:
            await db.delete(row)
    else:
        if row is None:
            row = Change(tenant_id=actor.tenant_id, lesson_id=lesson.id, day=origin)
            db.add(row)
        row.teacher_id, row.start_datetime, row.end_datetime = after
        row.actor_id, row.changed_at = actor.id, datetime.now(timezone.utc)
    await tell(db, actor.tenant_id, lesson, before, after)
    await db.commit()


async def tell(db, tenant, lesson, before, after):
    """How the hour stands now, to both teachers, the class and its parents. Hours that are over are only recorded."""
    if max(before[2], after[2] or before[2]) <= datetime.now(ISTANBUL):
        return
    room = await db.scalar(select(Classroom.name).where(Classroom.tenant_id == tenant, Classroom.id == lesson.classroom_id))
    what = f"{room} sınıfının {before[1]:%d.%m.%Y %H:%M} {lesson.subject} dersi"
    if after[0] is None:
        text = f"{what} yapılmayacak."
    else:
        name = full_name(*(await db.execute(select(User.first_name, User.last_name).where(User.tenant_id == tenant, User.id == after[0]))).one())
        text = f"{what} {'' if after[1] == before[1] else f'{after[1]:%d.%m.%Y %H:%M} saatinde '}yapılacak. Öğretmen: {name}."
    pupils = await members(db, tenant, lesson.classroom_id)
    parents = await db.scalars(select(StudentParent.parent_id).join(User, User.id == StudentParent.parent_id).where(
        *rights(tenant), StudentParent.student_id.in_(pupils), *active_users(tenant, UserRole.VELI)))
    await notify(db, tenant, "schedule", ({before[0], after[0], lesson.teacher_id} - {None}) | pupils | {*parents}, "Ders programı değişti", text)
