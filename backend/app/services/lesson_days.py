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


async def dated(db, tenant, first, days, *, gone=False):
    """Every lesson hour that takes place on these days. The number of queries does not grow with the timetable.

    `id` names the hour together with its day: the lesson itself, or the change when the hour came from another day.
    `origin` is the day in the weekly timetable. With `gone` the hours that were cancelled or moved away are listed too.
    """
    last = first + timedelta(days=days)
    lessons = {row.id: row for row in await db.scalars(select(Lesson).where(Lesson.tenant_id == tenant))}
    changes = {(row.lesson_id, row.day): row for row in await db.scalars(select(Change).where(Change.tenant_id == tenant, or_(
        and_(Change.day >= first, Change.day < last),
        and_(Change.start_datetime >= at(first, time.min), Change.start_datetime < at(last, time.min)))))}
    rooms = {row.id: row for row in await db.execute(select(Classroom.id, Classroom.name, Classroom.capacity).where(
        Classroom.tenant_id == tenant, Classroom.is_deleted.is_(False)))}
    staff = {row.id: row for row in await db.execute(select(User.id, User.first_name, User.last_name, TeacherProfile.branch).outerjoin(
        TeacherProfile, and_(TeacherProfile.user_id == User.id, TeacherProfile.tenant_id == tenant, TeacherProfile.is_deleted.is_(False))).where(
        User.tenant_id == tenant, User.id.in_({row.teacher_id for row in (*lessons.values(), *changes.values())} - {None})))}
    found = []

    def add(key, lesson, origin, start, end, teacher, state):
        if room := rooms.get(lesson.classroom_id):
            person, usual = staff[teacher], staff[lesson.teacher_id]
            found.append(Hour(
                id=key, lesson_id=lesson.id, origin=origin, day=start.date(), start=start, end=end, subject=lesson.subject,
                created=lesson.created_at, teacher_id=teacher, teacher=f"{person.first_name} {person.last_name}".strip(), branch=person.branch,
                room_id=room.id, room=room.name, capacity=room.capacity, state=state,
                usual_teacher=f"{usual.first_name} {usual.last_name}".strip(), usual_start=at(origin, lesson.start_time)))

    for day in (first + timedelta(days=offset) for offset in range(days)):
        for lesson in lessons.values():
            if lesson.day_of_week == day.weekday():
                usual = at(day, lesson.start_time), at(day, lesson.end_time), lesson.teacher_id
                change = changes.get((lesson.id, day))
                if change is None:
                    add(lesson.id, lesson, day, *usual, "usual")
                elif gone and (change.start_datetime is None or change.start_datetime.astimezone(APP_TZ).date() != day):
                    add(lesson.id, lesson, day, *usual, "left" if change.start_datetime else "cancelled")
    for change in changes.values():
        start = change.start_datetime and change.start_datetime.astimezone(APP_TZ)
        if start and first <= start.date() < last:
            lesson = lessons[change.lesson_id]
            add(lesson.id if start.date() == change.day else change.id, lesson, change.day, start, change.end_datetime.astimezone(APP_TZ),
                change.teacher_id, "teacher" if start == at(change.day, lesson.start_time) else "moved")
    return sorted(found, key=lambda hour: (hour.start, hour.end, hour.subject, str(hour.id)))


def overlapping(hours, start, end):
    return [hour for hour in hours if hour.start < end and hour.end > start]
