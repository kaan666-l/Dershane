"""The weekly timetable as dated hours, with the changes of single days.

Whatever asks what happens on a date asks here: the calendar, the roll, the missing marks, the free hours. So all of them
see the same last version.
"""
from datetime import datetime, time, timedelta
from types import SimpleNamespace as Hour

from sqlalchemy import and_, or_, select

from ..core.config import APP_TZ
from ..models import TeacherProfile, User
from ..models.classroom import Classroom
from ..models.etut import ClassSchedule as Lesson
from ..models.lesson_change import LessonChange as Change


def at(day, clock):
    return datetime.combine(day, clock, APP_TZ)


def in_force(lesson, day):
    """Whether the weekly timetable of this day has the lesson. `ends_on` is the first day without it."""
    return lesson.day_of_week == day.weekday() and (lesson.starts_on is None or lesson.starts_on <= day) and (
        lesson.ends_on is None or day < lesson.ends_on)


def not_over(day):
    """The lessons that are in force on this day or begin later."""
    return or_(Lesson.ends_on.is_(None), Lesson.ends_on > day)


def valid_on(day):
    return and_(not_over(day), or_(Lesson.starts_on.is_(None), Lesson.starts_on <= day))


def expand(lessons, changes, first, days, *, gone=False):
    """Every hour that takes place on these days, in order.

    `id` names the hour together with its day: the lesson itself, or the change when the hour came from another day.
    `origin` is the day in the weekly timetable. With `gone` the hours that were cancelled or moved away are listed too.
    """
    last, found = first + timedelta(days=days), []
    lessons, changes = {row.id: row for row in lessons}, {(row.lesson_id, row.day): row for row in changes}

    def add(key, lesson, origin, start, end, teacher, state):
        found.append(Hour(id=key, lesson_id=lesson.id, origin=origin, day=start.date(), start=start, end=end, subject=lesson.subject,
                          teacher_id=teacher, room_id=lesson.classroom_id, state=state, lesson=lesson))

    for day in (first + timedelta(days=offset) for offset in range(days)):
        for lesson in lessons.values():
            if in_force(lesson, day):
                usual = at(day, lesson.start_time), at(day, lesson.end_time), lesson.teacher_id
                change = changes.get((lesson.id, day))
                if change is None:
                    add(lesson.id, lesson, day, *usual, "usual")
                elif gone and (change.start_datetime is None or change.start_datetime.astimezone(APP_TZ).date() != day):
                    add(lesson.id, lesson, day, *usual, "left" if change.start_datetime else "cancelled")
    for change in changes.values():
        start, lesson = change.start_datetime and change.start_datetime.astimezone(APP_TZ), lessons.get(change.lesson_id)
        if start and lesson and first <= start.date() < last:
            add(lesson.id if start.date() == change.day else change.id, lesson, change.day, start, change.end_datetime.astimezone(APP_TZ),
                change.teacher_id, "teacher" if start == at(change.day, lesson.start_time) else "moved")
    return sorted(found, key=lambda hour: (hour.start, hour.end, hour.subject, str(hour.id)))


async def dated(db, tenant, first, days, *, gone=False):
    """The hours of these days with the names on them. The number of queries does not grow with the timetable."""
    last = first + timedelta(days=days)
    changes = (await db.scalars(select(Change).where(Change.tenant_id == tenant, or_(
        and_(Change.day >= first, Change.day < last),
        and_(Change.start_datetime >= at(first, time.min), Change.start_datetime < at(last, time.min)))))).all()
    lessons = (await db.scalars(select(Lesson).where(Lesson.tenant_id == tenant, or_(
        Lesson.id.in_({row.lesson_id for row in changes}), and_(not_over(first), or_(Lesson.starts_on.is_(None), Lesson.starts_on < last)))))).all()
    rooms = {row.id: row for row in await db.execute(select(Classroom.id, Classroom.name, Classroom.capacity).where(
        Classroom.tenant_id == tenant, Classroom.is_deleted.is_(False)))}
    staff = {row.id: row for row in await db.execute(select(User.id, User.first_name, User.last_name, TeacherProfile.branch).outerjoin(
        TeacherProfile, and_(TeacherProfile.user_id == User.id, TeacherProfile.tenant_id == tenant, TeacherProfile.is_deleted.is_(False))).where(
        User.tenant_id == tenant, User.id.in_({row.teacher_id for row in (*lessons, *changes)} - {None})))}
    found = [hour for hour in expand(lessons, changes, first, days, gone=gone) if hour.room_id in rooms]
    for hour in found:
        room, person, usual = rooms[hour.room_id], staff[hour.teacher_id], staff[hour.lesson.teacher_id]
        hour.room, hour.capacity, hour.created, hour.branch = room.name, room.capacity, hour.lesson.created_at, person.branch
        hour.teacher, hour.usual_teacher = (f"{one.first_name} {one.last_name}".strip() for one in (person, usual))
        hour.usual_start = at(hour.origin, hour.lesson.start_time)
    return found


def overlapping(hours, start, end):
    return [hour for hour in hours if hour.start < end and hour.end > start]
