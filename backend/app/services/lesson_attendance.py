"""Attendance of the weekly lessons by date. Study sessions have their own in attendance.py.

A student without a mark is never counted as absent. The missing marks are listed until someone gives them.
"""
from collections import defaultdict
from datetime import date, datetime, timedelta
from types import SimpleNamespace as Hour

from fastapi import HTTPException
from sqlalchemy import and_, func, select
from sqlalchemy.orm import aliased

from ..models import User, UserRole
from ..models.class_stay import ClassStay as Stay
from ..models.classroom import Classroom
from ..models.etut import ClassSchedule as Lesson, StudySession as Session
from ..models.lesson_attendance import LessonMark as Mark
from ..models.user import StudentProfile
from ..schemas.attendance import LessonItem, LessonRow, MissingRoll
from .attendance import LEGACY, roster_query
from .attendance_changes import Change, announce, correct, latest
from .planning import TREND_DAYS, daily_counts, day_start, full_name, in_class, room_join
from .study_assignment import active_users
from .study_calendar import ISTANBUL, calendar_data, conflict, conflicts, slot

MISSING_DAYS = 30
Teacher = aliased(User)


def own(query, actor, column):
    return query.where(column == actor.id) if actor.role == UserRole.OGRETMEN else query


async def hours_of(db, actor, first, days):
    """Every lesson hour of these days, by lesson and day. `blocked` names the holiday or leave that closes it."""
    tenant = actor.tenant_id
    rows = (await db.execute(own(
        select(Lesson, Classroom.name, User.first_name, User.last_name)
        .join(Classroom, room_join(Lesson.classroom_id, tenant))
        .join(User, and_(User.id == Lesson.teacher_id, User.tenant_id == tenant))
        .where(Lesson.tenant_id == tenant), actor, Lesson.teacher_id))).all()
    _, closed, leaves = await calendar_data(
        db, tenant, {row[0].teacher_id for row in rows}, day_start(first), day_start(first + timedelta(days=days)))
    hours = {}
    for day in (first + timedelta(days=offset) for offset in range(days)):
        for lesson, room, *teacher in rows:
            if lesson.day_of_week == day.weekday():
                start, end = (datetime.combine(day, clock, ISTANBUL) for clock in (lesson.start_time, lesson.end_time))
                hours[lesson.id, day] = Hour(
                    lesson_id=lesson.id, day=day, start=start, end=end, subject=lesson.subject, teacher_id=lesson.teacher_id,
                    teacher=full_name(*teacher), room_id=lesson.classroom_id, room=room, created=lesson.created_at,
                    blocked=conflict(start, end, closed + leaves[lesson.teacher_id], []))
    return hours


async def classes_of(db, tenant, rooms, past=None):
    """Active students of each class. With `past`, also those who were in it after that moment and have left it since.

    `since` and `until` say when somebody belonged to the class. What is asked about a day is answered with the class of that day.
    """
    people = defaultdict(list)
    for room, *person in await db.execute(
        select(Classroom.id, User.id, User.first_name, User.last_name, StudentProfile.class_branch,
               func.coalesce(StudentProfile.class_since, User.created_at), StudentProfile.class_since, StudentProfile.student_number)
        .select_from(StudentProfile).join(User, and_(User.id == StudentProfile.user_id, *active_users(tenant, UserRole.OGRENCI)))
        .join(Classroom, in_class(tenant)).where(
            StudentProfile.tenant_id == tenant, StudentProfile.is_deleted.is_(False), Classroom.id.in_(rooms))):
        people[room].append(Hour(**dict(zip(("id", "first", "last", "branch", "created", "since", "number"), person)), until=None))
    for stay, first, last in () if past is None else await db.execute(
        select(Stay, User.first_name, User.last_name).join(User, and_(User.id == Stay.student_id, User.tenant_id == tenant)).where(
            Stay.tenant_id == tenant, Stay.classroom_id.in_(rooms), Stay.ended_at > past, User.is_deleted.is_(False))):
        people[stay.classroom_id].append(Hour(
            id=stay.student_id, first=first, last=last, branch=stay.class_name, created=stay.started_at, since=stay.started_at, until=stay.ended_at))
    return people


def belongs(person, hour, start="since"):
    """The class in which the hour ended counts, so nobody is on two lists. A student without `since` never changed class."""
    began = getattr(person, start)
    return (began is None or began < hour.end) and (person.until is None or person.until >= hour.end)


async def sheets(db, actor, first, days):
    """Lists to print before they are needed. They are filled in by hand while the application cannot be reached."""
    pages, hours = defaultdict(list), await hours_of(db, actor, first, days)
    people = await classes_of(db, actor.tenant_id, {hour.room_id for hour in hours.values()})
    for hour in hours.values():
        if not hour.blocked:
            pages[hour.day, hour.room, hour.room_id].append(hour)
    return [dict(
        day=day, classroom=room,
        hours=[dict(start_datetime=hour.start, end_datetime=hour.end, subject=hour.subject, teacher=hour.teacher)
               for hour in sorted(found, key=lambda hour: (hour.start, str(hour.lesson_id)))],
        students=[dict(name=full_name(person.first, person.last), number=person.number)
                  for person in sorted(people[room_id], key=lambda person: (person.last, person.first, str(person.id)))],
    ) for (day, room, room_id), found in sorted(pages.items(), key=lambda page: (page[0][0], page[0][1], str(page[0][2]))) if people[room_id]]


async def roll(db, actor, day):
    """(hour, student, mark) by (lesson, student) for one day. Marks of lessons that left the timetable stay."""
    tenant = actor.tenant_id
    hours = await hours_of(db, actor, day, 1)
    people = await classes_of(db, tenant, {hour.room_id for hour in hours.values()}, day_start(day))
    entries = {(hour.lesson_id, person.id): (hour, person, None)
               for hour in hours.values() for person in people[hour.room_id] if belongs(person, hour)}
    for mark, room, teacher_first, teacher_last, first, last, branch in await db.execute(own(
        select(Mark, Classroom.name, Teacher.first_name, Teacher.last_name, User.first_name, User.last_name, StudentProfile.class_branch)
        .join(Classroom, and_(Classroom.id == Mark.classroom_id, Classroom.tenant_id == tenant))
        .join(Teacher, and_(Teacher.id == Mark.teacher_id, Teacher.tenant_id == tenant))
        .join(User, and_(User.id == Mark.student_id, User.tenant_id == tenant, User.is_deleted.is_(False)))
        .outerjoin(StudentProfile, and_(StudentProfile.user_id == User.id, StudentProfile.tenant_id == tenant,
                                        StudentProfile.is_deleted.is_(False)))
        .where(Mark.tenant_id == tenant, Mark.start_datetime >= day_start(day),
               Mark.start_datetime < day_start(day + timedelta(days=1))), actor, Mark.teacher_id)):
        hour = hours.get((mark.lesson_id, day)) or Hour(
            lesson_id=mark.lesson_id, day=day, start=mark.start_datetime, end=mark.end_datetime, subject=mark.subject,
            teacher_id=mark.teacher_id, teacher=full_name(teacher_first, teacher_last), room_id=mark.classroom_id, room=room,
            blocked=None)
        key = mark.lesson_id, mark.student_id
        entries[key] = hour, entries[key][1] if key in entries else Hour(id=mark.student_id, first=first, last=last, branch=branch), mark
    return dict(sorted(entries.items(), key=lambda entry: (
        entry[1][0].start, str(entry[0][0]), entry[1][1].last, entry[1][1].first, str(entry[0][1]))))


def serialize(hour, person, mark, now, corrections):
    return LessonRow(
        lesson_id=hour.lesson_id, day=hour.day, student_id=person.id, student_name=full_name(person.first, person.last),
        subject=hour.subject, teacher=hour.teacher, classroom=hour.room, class_branch=person.branch, start_datetime=hour.start,
        end_datetime=hour.end, status=mark and mark.status, note=mark and mark.note, editable=hour.start <= now and not hour.blocked,
        blocked_reason=hour.blocked, correction=corrections.get((hour.lesson_id, person.id, hour.start)))


async def load(db, actor, day: date):
    entries = await roll(db, actor, day)
    corrections = await latest(db, actor.tenant_id, "lesson", {lesson for lesson, _ in entries})
    now = datetime.now(ISTANBUL)
    return [serialize(*entry, now, corrections) for entry in entries.values()]


async def save(db, actor, items: list[LessonItem]):
    marks = {(item.day, item.lesson_id, item.student_id): item for item in items}
    if len(marks) != len(items):
        raise HTTPException(422, "Aynı öğrencinin aynı derste iki kaydı olamaz.")
    # Two people who mark the same hour take turns, also for the first mark of a student.
    for hour in sorted({f"{item.lesson_id}:{item.day}" for item in items}):
        await db.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(hour, 0))))
    now, changes, result = datetime.now(ISTANBUL), [], []
    for day in sorted({item.day for item in items}):
        entries = await roll(db, actor, day)
        for (marked, *key), item in marks.items():
            if marked != day:
                continue
            if tuple(key) not in entries:
                raise HTTPException(404, "Ders veya öğrenci bulunamadı.")
            hour, person, mark = entries[tuple(key)]
            if hour.start > now:
                raise HTTPException(400, "Başlamamış dersin yoklaması alınamaz.")
            if hour.blocked:
                raise HTTPException(400, hour.blocked)
            change = Change("lesson", hour.lesson_id, person.id, hour.subject, hour.start, hour.end, mark and mark.status, item.status)
            correct(db, actor, change, item.reason, now)
            changes.append(change)
            if mark is None:
                mark = Mark(tenant_id=actor.tenant_id, lesson_id=hour.lesson_id, student_id=person.id, teacher_id=hour.teacher_id,
                            classroom_id=hour.room_id, subject=hour.subject, start_datetime=hour.start, end_datetime=hour.end)
                db.add(mark)
            mark.status = item.status
            if "note" in item.model_fields_set:
                mark.note = (item.note or "").strip() or None
            result.append((hour, person, mark))
    await db.flush()
    corrections = await latest(db, actor.tenant_id, "lesson", {item.lesson_id for item in items})
    rows = [serialize(*entry, now, corrections) for entry in result]
    await announce(db, actor.tenant_id, changes)
    await db.commit()
    return rows


async def begun(db, actor, first, days):
    """Lesson hours of these days that have started, with the students who should have a mark, and every saved mark."""
    now, tenant = datetime.now(ISTANBUL), actor.tenant_id
    # A lesson counts from the moment it was added to the timetable, a student from the moment they registered.
    hours = {key: hour for key, hour in (await hours_of(db, actor, first, days)).items()
             if hour.start <= now and not hour.blocked and hour.end > hour.created}
    people = await classes_of(db, tenant, {hour.room_id for hour in hours.values()}, day_start(first))
    marks = defaultdict(dict)
    for lesson, start, student, status in await db.execute(own(
            select(Mark.lesson_id, Mark.start_datetime, Mark.student_id, Mark.status).where(
                Mark.tenant_id == tenant, Mark.start_datetime >= day_start(first),
                Mark.start_datetime < day_start(first + timedelta(days=days))), actor, Mark.teacher_id)):
        marks[lesson, start.astimezone(ISTANBUL).date()][student] = status
    expected = {key: {person.id for person in people[hour.room_id] if belongs(person, hour, "created")} for key, hour in hours.items()}
    return hours, expected, marks


async def trend(db, actor, today):
    """The lessons beside planning.attendance_trend. Hours that have not started are not counted."""
    first = today - timedelta(days=TREND_DAYS - 1)
    _, expected, marks = await begun(db, actor, first, TREND_DAYS)
    rows = []
    for key in {*expected, *marks}:
        given = marks.get(key, {})
        rows += [(key[1], student, status) for student, status in given.items()]
        rows += [(key[1], student, None) for student in expected.get(key, set()) - given.keys()]
    return daily_counts(rows, first)


async def missing(db, actor):
    """Finished lessons and sessions of the last 30 days in which at least one student has no mark."""
    now, tenant = datetime.now(ISTANBUL), actor.tenant_id
    first = now.date() - timedelta(days=MISSING_DAYS - 1)
    found = []
    if actor.role != UserRole.OGRENCI_KOCU:
        hours, expected, marks = await begun(db, actor, first, MISSING_DAYS)
        for key, hour in hours.items():
            if hour.end <= now and (left := len(expected[key] - marks.get(key, {}).keys())):
                found.append(MissingRoll(kind="lesson", id=hour.lesson_id, day=hour.day, start_datetime=hour.start, end_datetime=hour.end,
                                         subject=hour.subject, teacher=hour.teacher, place=hour.room,
                                         students=len(expected[key]), unmarked=left))
    sessions = defaultdict(list)
    for session, member, _, _, room, _ in await db.execute(roster_query(actor).where(
            User.is_active.is_(True), Session.start_datetime >= day_start(first), Session.end_datetime <= now)):
        sessions[session, room].append(member.attendance_status if member else session.attendance_status or LEGACY.get(session.status))
    blocked = await conflicts(db, tenant, {slot(session) for session, _ in sessions}, scheduling=False)
    teachers = dict((await db.execute(select(User.id, User.first_name + " " + User.last_name).where(
        User.tenant_id == tenant, User.id.in_({session.teacher_id for session, _ in sessions})))).all())
    for (session, room), marks in sessions.items():
        if (left := marks.count(None)) and not blocked.get(slot(session)):
            found.append(MissingRoll(kind="study", id=session.id, day=session.start_datetime.astimezone(ISTANBUL).date(),
                                     start_datetime=session.start_datetime, end_datetime=session.end_datetime, subject=session.subject,
                                     teacher=teachers[session.teacher_id], place=room, students=len(marks), unmarked=left))
    return sorted(found, key=lambda row: (row.start_datetime, str(row.id)), reverse=True)


async def history(db, tenant, student, teacher=None):
    """Saved lesson marks of one student, newest first."""
    query = select(Mark).where(Mark.tenant_id == tenant, Mark.student_id == student)
    return list(await db.scalars((query.where(Mark.teacher_id == teacher) if teacher else query).order_by(
        Mark.start_datetime.desc(), Mark.id)))
