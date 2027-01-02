"""The line for a taken study hour.

When the hour becomes free it is offered to the first student who can come, and is kept for that student until the offer
ends. Everything that decides about the hours of a teacher holds the row of the teacher first, as every booking does.
"""
from datetime import datetime, time, timedelta, timezone
from types import SimpleNamespace as Row

from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.orm import aliased

from ..models import User
from ..models.etut import StudySession as Session, StudySessionStatus as State, StudySessionStudent as Member
from ..models.study_wait import StudyWait as Wait
from ..schemas.institution import Rules, preferences
from ..schemas.study import StudySessionCreate
from .notification_service import notify
from .planning import full_name
from .study_assignment import book, validate_slot
from .study_calendar import ISTANBUL, check_teacher

MOST = 5  # Lines one student can stand in at the same time.
CLOSING = timedelta(hours=1)  # An offer ends at least this long before the hour,
SHORTEST = timedelta(minutes=15)  # and is not made when less than this is left to answer.


def now():
    return datetime.now(timezone.utc)


def day_and_time(moment):
    return f"{moment.astimezone(ISTANBUL):%d.%m.%Y %H:%M}"


async def hold(db, tenant, *people):
    await db.execute(select(User.id).where(User.tenant_id == tenant, User.id.in_(people)).order_by(User.id).with_for_update(key_share=True))


def waiting(tenant, *only):
    return select(Wait).where(Wait.tenant_id == tenant, Wait.outcome.is_(None), *only).order_by(
        Wait.start_datetime, Wait.position).execution_options(populate_existing=True)


def taken(tenant, teacher, *only):
    return select(Session).where(Session.tenant_id == tenant, Session.teacher_id == teacher, Session.is_deleted.is_(False),
                                 Session.status.in_([State.PENDING, State.CONFIRMED]), Session.start_datetime > now(), *only)


def belongs_to(tenant, student):
    """Sessions of this student, alone or in a group."""
    return or_(Session.student_id == student, Session.id.in_(select(Member.session_id).where(Member.tenant_id == tenant, Member.student_id == student)))


async def obstacle(db, tenant, wait, without=None):
    """Why the student could not come at that time, apart from the session `without`. The booking itself checks again under its locks."""
    try:
        await validate_slot(db, tenant, Row(teacher_id=wait.teacher_id, classroom_id=None, start_datetime=wait.start_datetime,
                                            end_datetime=wait.end_datetime), [wait.student_id], moving=without, lock=False)
    except HTTPException as exc:
        return exc


async def hours(db, actor, teacher, day):
    """The coming hours of one day that are taken. Who has them is not told."""
    tenant = actor.tenant_id
    await check_teacher(db, tenant, teacher, allow_coach=False)
    first = datetime.combine(day, time.min, ISTANBUL)
    rows = (await db.scalars(taken(tenant, teacher, Session.start_datetime >= first, Session.start_datetime < first + timedelta(days=1)).where(
        Session.id.not_in(select(Session.id).where(Session.tenant_id == tenant, belongs_to(tenant, actor.id)))).order_by(Session.start_datetime))).all()
    lines = {}
    for wait in await db.scalars(waiting(tenant, Wait.teacher_id == teacher, Wait.start_datetime.in_({row.start_datetime for row in rows}))):
        lines.setdefault(wait.start_datetime, set()).add(wait.student_id)
    return [dict(start_datetime=row.start_datetime, end_datetime=row.end_datetime, waiting=len(lines.get(row.start_datetime, ())),
                 mine=actor.id in lines.get(row.start_datetime, ())) for row in rows]


async def join(db, actor, data):
    tenant = actor.tenant_id
    await check_teacher(db, tenant, data.teacher_id, allow_coach=False)
    await hold(db, tenant, data.teacher_id, actor.id)
    session = await db.scalar(taken(tenant, data.teacher_id, Session.start_datetime == data.start_datetime))
    if session is None:
        raise HTTPException(409, "Bu saat artık dolu değil. Müsait saatleri yenileyip doğrudan talep gönderin.")
    if await db.scalar(select(Session.id).where(Session.id == session.id, belongs_to(tenant, actor.id))):
        raise HTTPException(409, "Bu saat zaten sizin.")
    others = (await db.scalars(waiting(tenant, Wait.student_id == actor.id, Wait.start_datetime > now()))).all()
    if any((row.teacher_id, row.start_datetime) == (session.teacher_id, session.start_datetime) for row in others):
        raise HTTPException(409, "Bu saat için zaten sıradasınız.")
    if len(others) >= MOST:
        raise HTTPException(409, f"En fazla {MOST} saat için sıraya girebilirsiniz. Önce birinden çıkın.")
    wait = Wait(tenant_id=tenant, student_id=actor.id, teacher_id=session.teacher_id, subject=data.subject,
                start_datetime=session.start_datetime, end_datetime=session.end_datetime)
    if problem := await obstacle(db, tenant, wait, session.id):
        raise problem
    db.add(wait)
    await db.commit()


async def mine(db, actor):
    tenant = actor.tenant_id
    ahead = aliased(Wait)
    place = select(func.count()).where(ahead.tenant_id == tenant, ahead.outcome.is_(None), ahead.teacher_id == Wait.teacher_id,
                                       ahead.start_datetime == Wait.start_datetime, ahead.position <= Wait.position).correlate(Wait).scalar_subquery()
    rows = await db.execute(waiting(tenant, Wait.student_id == actor.id, Wait.start_datetime > now()).join(User, User.id == Wait.teacher_id).where(
        User.tenant_id == tenant).add_columns(place, User.first_name, User.last_name))
    return [dict(id=row.id, teacher=full_name(*name), subject=row.subject, start_datetime=row.start_datetime, end_datetime=row.end_datetime,
                 place=number, offered_until=offered(row)) for row, number, *name in rows]


def offered(wait):
    return wait.offered_until if wait.offered_until and wait.offered_until > now() else None


async def lines(db, tenant):
    """Every line with its students in order, for the manager."""
    teacher = aliased(User)
    found = {}
    for row, first, last, *name in await db.execute(waiting(tenant, Wait.start_datetime > now()).join(User, User.id == Wait.student_id).join(
            teacher, teacher.id == Wait.teacher_id).where(User.tenant_id == tenant, teacher.tenant_id == tenant).add_columns(
            User.first_name, User.last_name, teacher.first_name, teacher.last_name)):
        line = found.setdefault((row.start_datetime, row.teacher_id), dict(
            teacher=full_name(*name), start_datetime=row.start_datetime, end_datetime=row.end_datetime, students=[]))
        line["students"].append(dict(student=full_name(first, last), subject=row.subject, offered_until=offered(row)))
    return list(found.values())


async def own(db, actor, key):
    """The student's place in a line, held together with the teacher."""
    query = waiting(actor.tenant_id, Wait.id == key, Wait.student_id == actor.id)
    wait = await db.scalar(query)
    if wait is None:
        raise HTTPException(404, "Sıra kaydı bulunamadı. Sayfayı yenileyin.")
    await hold(db, actor.tenant_id, wait.teacher_id, actor.id)
    wait = await db.scalar(query.with_for_update(of=Wait))
    if wait is None:
        raise HTTPException(404, "Sıra kaydı bulunamadı. Sayfayı yenileyin.")
    return wait


async def accept(db, actor, key):
    """The same request as any other, for the hour that was kept. The flushed session is returned, the caller commits."""
    wait = await own(db, actor, key)
    if not offered(wait):
        raise HTTPException(409, "Bu saat şu anda sizin için ayrılmış değil. Sıranız geldiğinde haber verilir.")
    return await book(db, actor.tenant_id, actor.id, StudySessionCreate(
        teacher_id=wait.teacher_id, subject=wait.subject, start_datetime=wait.start_datetime, end_datetime=wait.end_datetime))


async def leave(db, actor, key):
    wait = await own(db, actor, key)
    wait.outcome = "left"
    await db.flush()
    await advance(db, actor.tenant_id, wait.teacher_id)
    await db.commit()


async def advance(db, tenant, teacher):
    """Offer each free hour of this teacher to the first one in its line who can come. The caller commits."""
    await hold(db, tenant, teacher)
    moment, rows = now(), []
    for wait in await db.scalars(waiting(tenant, Wait.teacher_id == teacher)):
        if wait.start_datetime <= moment:
            wait.outcome = "passed"
        elif wait.offered_until and wait.offered_until <= moment:
            wait.outcome = "missed"
            await notify(db, tenant, "session", [wait.student_id], "Ayrılan süre doldu",
                         f"{wait.subject} · {day_and_time(wait.start_datetime)} saati sıradaki öğrenciye geçti. İsterseniz yeniden sıraya girebilirsiniz.")
        else:
            rows.append(wait)
    await db.flush()
    if not any(wait.offered_until is None for wait in rows):
        return
    rules = Rules(**(await preferences(db, tenant)).get("rules", {}))
    busy = [(row.start_datetime, row.end_datetime) for row in await db.scalars(taken(tenant, teacher))] + [
        (wait.start_datetime, wait.end_datetime) for wait in rows if wait.offered_until]
    for wait in rows:
        until = min(moment + timedelta(hours=rules.offer), wait.start_datetime - CLOSING)
        if wait.offered_until or until - moment < SHORTEST or any(
                start < wait.end_datetime and end > wait.start_datetime for start, end in busy) or await obstacle(db, tenant, wait):
            continue
        wait.offered_until = until
        busy.append((wait.start_datetime, wait.end_datetime))
        await notify(db, tenant, "session", [wait.student_id], "Beklediğiniz saat boşaldı",
                     f"{wait.subject} · {day_and_time(wait.start_datetime)}. {day_and_time(until)} saatine kadar sizin için ayrıldı. "
                     "Etütler ve Görüşmeler sayfasından saati alın veya vazgeçin.")
    await db.flush()


async def sweep(db, tenant):
    """What no cancellation tells: offers that ended, and hours that are free for another reason, such as a leave that was deleted."""
    teachers = (await db.scalars(select(Wait.teacher_id).where(Wait.tenant_id == tenant, Wait.outcome.is_(None)).distinct().order_by(Wait.teacher_id))).all()
    for teacher in teachers:
        await advance(db, tenant, teacher)
        await db.commit()
