from collections import defaultdict
from datetime import datetime, time, timezone
from functools import lru_cache
from zoneinfo import ZoneInfo

import holidays
from fastapi import HTTPException
from sqlalchemy import select

from ..models import TeacherAvailability, TeacherLeave, TenantHoliday, User, UserRole

ISTANBUL = ZoneInfo("Europe/Istanbul")


@lru_cache(maxsize=16)
def official_days(year, category):
    return holidays.TR(years=year, categories=category, language="tr", expand=False)


async def check_teacher(db, tenant, teacher_id, lock=False):
    query = select(User.id).where(
        User.tenant_id == tenant, User.id == teacher_id, User.role == UserRole.OGRETMEN,
        User.is_active.is_(True), User.is_deleted.is_(False),
    )
    if not await db.scalar(query.with_for_update() if lock else query):
        raise HTTPException(404, "Aktif öğretmen bulunamadı.")


def conflict(start, end, closures, windows):
    local = start.astimezone(ISTANBUL)
    finish = end.astimezone(ISTANBUL)
    day = local.date()
    if start >= end or finish.date() != day:
        return "Etüt aynı gün içinde başlayıp bitmeli."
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


async def conflicts(db, tenant, slots):
    # One batch per roster, regardless of group size.
    if not slots:
        return {}
    teachers = {teacher for teacher, _, _ in slots}
    first = min(start for _, start, _ in slots)
    last = max(end for _, _, end in slots)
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
    result = {}
    for teacher, start, end in slots:
        reason = conflict(start, end, closed + leaves[teacher], windows[teacher])
        if reason:
            result[teacher, start, end] = reason
    return result


def slot(session):
    return session.teacher_id, session.start_datetime, session.end_datetime


async def require_available(db, tenant, sessions):
    blocked = await conflicts(db, tenant, {slot(session) for session in sessions})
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
