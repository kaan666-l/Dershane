"""What follows a saved mark, the same for lessons and study sessions: its correction, and the word to the parents."""
from collections import namedtuple

from fastapi import HTTPException
from sqlalchemy import and_, func, select

from ..models import StudentParent, Tenant, User, UserRole
from ..models.etut import (
    StudySession as Session, StudySessionStatus as State, StudySessionStudent as Member, member_join, participant_id,
)
from ..models.lesson_attendance import AttendanceCorrection as Correction, LessonMark
from ..schemas.institution import Rules
from .notification_service import notify
from .parent_rights import rights
from .staff_scope import advisers
from .study_calendar import ISTANBUL

# event is the session or the lesson. old is None for a first mark.
Change = namedtuple("Change", "kind event student subject start end old new")
NAMES = {"present": "Var", "late": "Geç", "absent": "Yok", "excused": "İzinli"}
TITLES = {"lesson": ("Ders yoklaması", "dersinde"), "study": ("Etüt yoklaması", "etüdünde")}


def correct(db, actor, change, reason, now):
    """While the hour lasts a teacher may simply change a mark. Afterwards a change needs its reason. Both are kept."""
    if change.old in (None, change.new):
        return
    reason = " ".join((reason or "").split()) or None
    if change.end <= now and not reason:
        raise HTTPException(422, "Kaydedilmiş yoklamayı değiştirmek için düzeltme nedenini yazın.")
    db.add(Correction(tenant_id=actor.tenant_id, actor_id=actor.id, student_id=change.student, kind=change.kind,
                      event_id=change.event, subject=change.subject, start_datetime=change.start,
                      old_status=change.old, new_status=change.new, reason=reason))


async def latest(db, tenant, kind, events):
    """The last correction of each mark, by (event, student, start)."""
    rows = await db.execute(select(Correction, User.first_name, User.last_name).join(
        User, and_(User.tenant_id == Correction.tenant_id, User.id == Correction.actor_id)
    ).where(Correction.tenant_id == tenant, Correction.kind == kind, Correction.event_id.in_(events)
            ).distinct(Correction.event_id, Correction.student_id, Correction.start_datetime
                       ).order_by(Correction.event_id, Correction.student_id, Correction.start_datetime, Correction.created_at.desc()))
    return {(row.event_id, row.student_id, row.start_datetime): dict(
        old=row.old_status, new=row.new_status, reason=row.reason, by=f"{first} {last}".strip(), at=row.created_at)
        for row, first, last in rows}


async def absences(db, tenant, student):
    """Saved absences of a student in lessons and study sessions together."""
    studies = select(func.count()).select_from(Session).outerjoin(Member, member_join).where(
        Session.tenant_id == tenant, Session.is_deleted.is_(False), participant_id == student,
        Session.status.in_([State.CONFIRMED, State.COMPLETED, State.ABSENT]),
        (Member.attendance_status == "absent") | (
            Session.student_id.is_not(None) & ((Session.attendance_status == "absent") |
            (Session.attendance_status.is_(None) & (Session.status == State.ABSENT)))))
    lessons = select(func.count()).select_from(LessonMark).where(
        LessonMark.tenant_id == tenant, LessonMark.student_id == student, LessonMark.status == "absent")
    return await db.scalar(studies) + await db.scalar(lessons)


async def announce(db, tenant_id, changes):
    """Tell the parents about a new absence and about an absence that was a mistake, and the staff about the limit."""
    changes = [change for change in changes if change.old != change.new and "absent" in (change.old, change.new)]
    tenant = await db.get(Tenant, tenant_id)
    if not changes or not tenant or not tenant.preferences.get("events", {}).get("absence", True):
        return
    limit = Rules(**tenant.preferences.get("rules", {})).absences
    await db.flush()
    for student in sorted({change.student for change in changes}):
        # The lock lets two teachers who mark the same student count one after the other.
        name = await db.scalar(select(User.first_name).where(
            User.id == student, User.tenant_id == tenant_id).with_for_update())
        parents = (await db.scalars(select(StudentParent.parent_id).join(
            User, User.id == StudentParent.parent_id).where(
            *rights(tenant_id), StudentParent.student_id == student, User.tenant_id == tenant_id,
            User.is_active.is_(True), User.is_deleted.is_(False), User.role == UserRole.VELI))).all()
        own = [change for change in changes if change.student == student]
        for change in own:
            title, place = TITLES[change.kind]
            when = f"{change.start.astimezone(ISTANBUL):%d.%m.%Y %H:%M} {change.subject} {place}"
            text = f"{name}, {when} yok olarak işaretlendi." if change.new == "absent" else (
                f"{name} için düzeltme: {when} “Yok” kaydı “{NAMES[change.new]}” olarak değiştirildi.")
            await notify(db, tenant_id, "absence", parents, title, text, reference=change.event, student=student)
        added = sum(1 if change.new == "absent" else -1 for change in own)
        count = await absences(db, tenant_id, student)
        if count - added < limit <= count:
            managers = await db.scalars(select(User.id).where(
                User.tenant_id == tenant_id, User.is_active.is_(True), User.is_deleted.is_(False),
                User.role == UserRole.MUDUR))
            staff = {*managers, *(await advisers(db, tenant_id, [student]))[student]}
            await notify(db, tenant_id, "absence", staff, "Devamsızlık sınırına ulaşıldı",
                         f"{name} için {count} yok kaydı var.", reference=student)
