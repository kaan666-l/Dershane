from collections import defaultdict
from datetime import datetime, time, timedelta, timezone
from functools import lru_cache
from zoneinfo import ZoneInfo

import holidays
from fastapi import HTTPException
from sqlalchemy import or_, select

from ..models.etut import StudySession as Session, StudySessionStatus as State, StudySessionStudent as Member
from ..models.study_wait import StudyWait as Wait
from ..models.user import StudentProfile
from ..schemas.institution import Hours, preferences
from ..models import TeacherAvailability, TeacherLeave, TenantHoliday, User, UserRole
from .lesson_days import dated, overlapping

ISTANBUL = ZoneInfo("Europe/Istanbul")


@lru_cache(maxsize=16)
def official_days(year, category):
    return holidays.TR(years=year, categories=category, language="tr", expand=False)


async def check_teacher(db, tenant, teacher_id, lock=False, allow_coach=True):
    roles = [UserRole.OGRETMEN, UserRole.OGRENCI_KOCU] if allow_coach else [UserRole.OGRETMEN]
    query = select(User.id).where(
        User.tenant_id == tenant, User.id == teacher_id, User.role.in_(roles),
        User.is_active.is_(True), User.is_deleted.is_(False),
    )
    if not await db.scalar(query.with_for_update() if lock else query):
        raise HTTPException(404, "Aktif öğretmen bulunamadı.")


def conflict(start, end, closures, windows, hours=None):
    local = start.astimezone(ISTANBUL)
    finish = end.astimezone(ISTANBUL)
    day = local.date()
    if start >= end or finish.date() != day:
        return "Etüt aynı gün içinde başlayıp bitmeli."
    if hours and (day.weekday() not in hours.days or local.time() < time.fromisoformat(hours.start)
                  or finish.time() > time.fromisoformat(hours.end)):
        return "Kurumun açık olduğu gün ve saatleri seçin."
    name = official_days(day.year, "public").get(day)
    if not name and finish.time() > time(13):
        name = official_days(day.year, "half_day").get(day)
    if name:
        return f"Resmî tatil · {name}"
    for left, right, reason in closures:
        if left < end and right > start:
            return reason
    # Without a weekly template existing teachers remain unrestricted.
    if windows:
        cursor = local.time()
        for weekday, left, right in windows:
            if weekday == local.weekday() and left <= cursor < right:
                cursor = right
                if cursor >= finish.time():
                    return None
        return "Etüt öğretmenin müsait saatleri dışında."
    return None


async def conflicts(db, tenant, slots, *, scheduling=True):
    """Why each slot is closed. One batch per roster, regardless of group size.

    Opening hours and a teacher's free hours are for planning. Attendance turns `scheduling` off: a later change of those
    hours must not close, or hide, a session that took place.
    """
    if not slots:
        return {}
    teachers = {teacher for teacher, _, _ in slots}
    first = min(start for _, start, _ in slots)
    last = max(end for _, _, end in slots)
    windows, closed, leaves = await calendar_data(db, tenant, teachers, first, last)
    hours = Hours(**(await preferences(db, tenant)).get("hours", {})) if scheduling else None
    result = {}
    for teacher, start, end in slots:
        reason = conflict(start, end, closed + leaves[teacher], windows[teacher] if scheduling else [], hours)
        if reason:
            result[teacher, start, end] = reason
    return result


def slot(session):
    return session.teacher_id, session.start_datetime, session.end_datetime


async def require_available(db, tenant, sessions, *, scheduling=True):
    blocked = await conflicts(db, tenant, {slot(session) for session in sessions}, scheduling=scheduling)
    if blocked:
        raise HTTPException(400, next(iter(blocked.values())))


async def retire(db, model, tenant, row_id):
    row = await db.scalar(select(model).where(
        model.tenant_id == tenant, model.id == row_id, model.is_deleted.is_(False),
    ).with_for_update())
    if not row:
        raise HTTPException(404, "Takvim kaydı bulunamadı.")
    row.is_deleted = True
    row.deleted_at = datetime.now(timezone.utc)
    await db.commit()


async def calendar_data(db, tenant, teachers, first, last):
    windows, leaves = defaultdict(list), defaultdict(list)
    for row in await db.scalars(select(TeacherAvailability).where(
        TeacherAvailability.tenant_id == tenant, TeacherAvailability.teacher_id.in_(teachers),
        TeacherAvailability.is_deleted.is_(False),
    ).order_by(TeacherAvailability.start_time)):
        windows[row.teacher_id].append((row.day_of_week, row.start_time, row.end_time))

    def overlapping(model):
        return select(model).where(model.tenant_id == tenant, model.is_deleted.is_(False),
                                   model.start_datetime < last, model.end_datetime > first)

    closed = [(r.start_datetime, r.end_datetime, f"Kurum tatili · {r.name}")
              for r in await db.scalars(overlapping(TenantHoliday))]
    for row in await db.scalars(overlapping(TeacherLeave).where(TeacherLeave.teacher_id.in_(teachers))):
        leaves[row.teacher_id].append((row.start_datetime, row.end_datetime, "Öğretmen izinli."))
    return windows, closed, leaves


async def lesson_conflict(db, tenant, teacher, start, end, rooms):
    """Whether the teacher or one of these classes has a lesson at that time, with the changes of that day."""
    lessons = overlapping(await dated(db, tenant, start.astimezone(ISTANBUL).date(), 1), start, end)
    return any(lesson.teacher_id == teacher or lesson.room_id in rooms for lesson in lessons)


async def openings(db, tenant, teacher, day, days, room=None, student=None):
    """Subtract busy intervals from the same weekly windows used at booking."""
    first = datetime.combine(day, time.min, ISTANBUL)
    last = first + timedelta(days=days)
    windows, closed, leaves = await calendar_data(db, tenant, {teacher}, first, last)
    intervals = [(l, r) for l, r, _ in closed + leaves[teacher]]
    rooms = [room] if room else []
    conditions = [Session.teacher_id == teacher]
    if room:
        conditions.append(Session.classroom_id == room)
    if student:
        rooms.extend(await db.scalars(select(StudentProfile.classroom_id).where(
            StudentProfile.tenant_id == tenant, StudentProfile.user_id == student,
            StudentProfile.is_deleted.is_(False))))
        groups = select(Member.session_id).where(Member.tenant_id == tenant, Member.student_id == student)
        conditions.extend([Session.student_id == student, Session.id.in_(groups)])
    intervals.extend(await db.execute(select(Session.start_datetime, Session.end_datetime).where(
        Session.tenant_id == tenant, Session.is_deleted.is_(False), Session.status != State.CANCELLED,
        Session.start_datetime < last, Session.end_datetime > first, or_(*conditions))))
    # A free hour that is kept for a student in its line is open to that student only.
    kept = select(Wait.start_datetime, Wait.end_datetime).where(
        Wait.tenant_id == tenant, Wait.teacher_id == teacher, Wait.outcome.is_(None), Wait.offered_until > datetime.now(ISTANBUL))
    intervals.extend(await db.execute(kept.where(Wait.student_id != student) if student else kept))
    intervals.extend((lesson.start, lesson.end) for lesson in await dated(db, tenant, day, days)
                     if lesson.teacher_id == teacher or lesson.room_id in rooms)
    prefs = await preferences(db, tenant)
    hours_rule = Hours(**prefs.get("hours", {}))
    result = []
    weekly = defaultdict(list)
    for weekday, left, right in windows[teacher]:
        ranges = weekly[weekday]
        if ranges and ranges[-1][1] >= left:
            ranges[-1] = (ranges[-1][0], max(right, ranges[-1][1]))
        else:
            ranges.append((left, right))
    for index in range(days):
        date = day + timedelta(days=index)
        if date.weekday() not in hours_rule.days or date in official_days(date.year, "public"):
            continue
        limit = time(13) if date in official_days(date.year, "half_day") else time(23, 59)
        limit = min(limit, time.fromisoformat(hours_rule.end))
        midnight = datetime.combine(date, time.fromisoformat(hours_rule.start), ISTANBUL)
        if student:
            midnight = max(midnight, datetime.now(ISTANBUL).replace(second=0, microsecond=0) + timedelta(minutes=1))
        hours = weekly[date.weekday()] if windows[teacher] else [(time.min, limit)]
        for left, right in hours:
            cursor = max(midnight, datetime.combine(date, left, ISTANBUL))
            finish = datetime.combine(date, min(right, limit), ISTANBUL)
            for start, end in sorted(intervals) + [(finish, finish)]:
                if start > cursor and cursor < finish:
                    result.append(dict(day=date, start=cursor.strftime("%H:%M"),
                                       end=min(start, finish).astimezone(ISTANBUL).strftime("%H:%M")))
                cursor = max(cursor, end.astimezone(ISTANBUL))
                if cursor >= finish:
                    break
    return result, "hours" in prefs
