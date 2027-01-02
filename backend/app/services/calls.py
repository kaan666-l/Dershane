"""Calls to the parents of a student whose absences repeat.

A task is about the absences nobody has called for yet. It opens when they reach the limit of the institution, follows
every later mark and correction, and keeps its absences when it is closed. So one absence never leads to two tasks.
"""
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import and_, literal, select

from ..core.config import APP_TZ
from ..models import StudentParent, StudentProfile, User, UserRole
from ..models.call_task import CallNote as Note, CallTask as Task
from ..models.etut import StudySession as Session, StudySessionStatus as State, StudySessionStudent as Member, member_join, participant_id
from ..models.lesson_attendance import LessonMark
from .names import full_name
from .notification_service import notify
from .parent_rights import rights
from .staff_scope import advisers, limit as own_students, require_students

CALLERS = (UserRole.MUDUR, UserRole.REHBERLIKCI, UserRole.OGRENCI_KOCU)
LATEST = 200  # Closed tasks that are shown.
LONGEST = 365  # Days to the next call.


def today():
    return datetime.now(APP_TZ).date()


async def absences(db, tenant, student):
    """Saved absences of a student in lessons and study sessions together, oldest first."""
    studies = select(literal("study"), Session.id, Session.subject, Session.start_datetime).select_from(Session).outerjoin(Member, member_join).where(
        Session.tenant_id == tenant, Session.is_deleted.is_(False), participant_id == student,
        Session.status.in_([State.CONFIRMED, State.COMPLETED, State.ABSENT]),
        (Member.attendance_status == "absent") | (
            Session.student_id.is_not(None) & ((Session.attendance_status == "absent") |
            (Session.attendance_status.is_(None) & (Session.status == State.ABSENT)))))
    lessons = select(literal("lesson"), LessonMark.lesson_id, LessonMark.subject, LessonMark.start_datetime).where(
        LessonMark.tenant_id == tenant, LessonMark.student_id == student, LessonMark.status == "absent")
    rows = [*(await db.execute(studies)), *(await db.execute(lessons))]
    return [dict(kind=kind, event=str(event), subject=subject, start=start.astimezone(timezone.utc).isoformat())
            for kind, event, subject, start in sorted(rows, key=lambda row: (row[3], str(row[1])))]


def same(event):
    return event["kind"], event["event"], event["start"]


async def follow(db, tenant, student, limit):
    """Bring the student's task in line with the marks. Returns the number of absences when a call has become necessary.

    The caller holds the row of the student, so two teachers who mark at the same time come here one after the other.
    """
    absent = await absences(db, tenant, student)
    tasks = (await db.scalars(select(Task).where(Task.tenant_id == tenant, Task.student_id == student, Task.kind == "absence").order_by(
        Task.id).with_for_update().execution_options(populate_existing=True))).all()
    handled = {same(event) for task in tasks if task.state == "done" for event in task.events}
    left = [event for event in absent if same(event) not in handled]
    task, now = next((task for task in tasks if task.state != "done"), None), datetime.now(timezone.utc)
    if task and task.state == "open":
        if len(left) < min(limit, len(task.events)):
            task.state, task.closed_at = "withdrawn", now
        task.events = left
    elif len(left) >= limit:
        if task is None:
            task = Task(tenant_id=tenant, student_id=student)
            db.add(task)
        task.events, task.state, task.opened_at, task.closed_at = left, "open", now, None
        task.due_on = today() + timedelta(days=1)
        return len(absent)
    return 0


async def managers(db, tenant):
    return (await db.execute(select(User.id, User.first_name, User.last_name).where(
        User.tenant_id == tenant, User.role == UserRole.MUDUR, User.is_active.is_(True), User.is_deleted.is_(False)).order_by(
        User.first_name, User.last_name, User.id))).all()


async def staff_for(db, tenant, students):
    """{student: people who may be asked to call}."""
    near = await advisers(db, tenant, students)
    people = {row.id: full_name(row.first_name, row.last_name) for row in await db.execute(select(
        User.id, User.first_name, User.last_name).where(User.tenant_id == tenant, User.id.in_({person for group in near.values() for person in group})))}
    always = [dict(id=row.id, name=full_name(row.first_name, row.last_name)) for row in await managers(db, tenant)]
    return {student: sorted((dict(id=person, name=people[person]) for person in near[student]), key=lambda row: row["name"]) + always
            for student in students}


async def described(db, actor, query):
    """The tasks of `query` with everything the person who calls needs to know."""
    tenant = actor.tenant_id
    rows = (await db.execute(query.add_columns(User.first_name, User.last_name, StudentProfile.class_branch).join(
        User, and_(User.tenant_id == Task.tenant_id, User.id == Task.student_id)).outerjoin(StudentProfile, and_(
            StudentProfile.tenant_id == Task.tenant_id, StudentProfile.user_id == Task.student_id, StudentProfile.is_deleted.is_(False))))).all()
    tasks, students = [row[0] for row in rows], {row[0].student_id for row in rows}
    notes, contacts = defaultdict(list), defaultdict(list)
    for note, *name in await db.execute(select(Note, User.first_name, User.last_name).join(User, and_(
            User.tenant_id == Note.tenant_id, User.id == Note.actor_id)).where(
            Note.tenant_id == tenant, Note.task_id.in_({task.id for task in tasks})).order_by(Note.created_at.desc(), Note.id)):
        notes[note.task_id].append(dict(result=note.result, text=note.text, next_on=note.next_on, actor=full_name(*name), created_at=note.created_at))
    # Only a parent who may see the attendance is called about it.
    for link, parent in await db.execute(select(StudentParent, User).join(User, and_(
            User.tenant_id == StudentParent.tenant_id, User.id == StudentParent.parent_id)).where(
            *rights(tenant), StudentParent.student_id.in_(students), User.is_deleted.is_(False)).order_by(User.first_name, User.last_name, User.id)):
        contacts[link.student_id].append(dict(name=full_name(parent.first_name, parent.last_name), relation=link.relation, phone=parent.phone))
    staff = await staff_for(db, tenant, students) if actor.role == UserRole.MUDUR else {}
    names = {key: full_name(*name) for key, *name in await db.execute(select(User.id, User.first_name, User.last_name).where(
        User.tenant_id == tenant, User.id.in_({task.assignee_id for task in tasks if task.assignee_id})))}
    return [dict(
        id=task.id, student_id=task.student_id, student=full_name(first, last), class_branch=branch, state=task.state, due_on=task.due_on,
        assignee=dict(id=task.assignee_id, name=names[task.assignee_id]) if task.assignee_id else None, opened_at=task.opened_at,
        closed_at=task.closed_at, events=task.events, notes=notes[task.id], contacts=contacts[task.student_id], staff=staff.get(task.student_id, []),
    ) for task, first, last, branch in rows]


async def tasks(db, actor, closed):
    query = own_students(select(Task).where(Task.tenant_id == actor.tenant_id), actor, Task.student_id)
    if closed:
        query = query.where(Task.state != "open").order_by(Task.closed_at.desc(), Task.id).limit(LATEST)
    else:
        query = query.where(Task.state == "open", User.is_active.is_(True), User.is_deleted.is_(False)).order_by(Task.due_on, Task.opened_at, Task.id)
    return await described(db, actor, query)


async def one(db, actor, key):
    """An open task of a student the actor is responsible for, locked."""
    task = await db.scalar(select(Task).where(Task.tenant_id == actor.tenant_id, Task.id == key).with_for_update())
    if task is None:
        raise HTTPException(404, "Arama bulunamadı. Sayfayı yenileyin.")
    await require_students(db, actor, [task.student_id])
    if task.state != "open":
        raise HTTPException(409, "Bu arama kapanmış. Sayfayı yenileyin.")
    return task


async def result(db, actor, key, data):
    task, day = await one(db, actor, key), today()
    if data.next_on and not day <= data.next_on <= day + timedelta(days=LONGEST):
        raise HTTPException(400, "Sıradaki arama için bugünü veya sonraki bir günü seçin.")
    db.add(Note(tenant_id=actor.tenant_id, task_id=task.id, actor_id=actor.id, result=data.result, text=data.text, next_on=data.next_on))
    if data.next_on:
        task.due_on = data.next_on
    else:
        task.state, task.closed_at = "done", datetime.now(timezone.utc)
    return await saved(db, actor, task)


async def assign(db, actor, key, staff_id):
    task = await one(db, actor, key)
    if staff_id and staff_id not in {person["id"] for person in (await staff_for(db, actor.tenant_id, [task.student_id]))[task.student_id]}:
        raise HTTPException(404, "Seçilen kişi bu öğrenciden sorumlu değil. Listeyi yenileyin.")
    if staff_id and staff_id not in (task.assignee_id, actor.id):
        name = await db.scalar(select(User.first_name).where(User.tenant_id == actor.tenant_id, User.id == task.student_id))
        await notify(db, actor.tenant_id, "absence", [staff_id], "Size bir veli araması verildi",
                     f"{name} için {len(task.events)} yok kaydı var. Son gün {task.due_on:%d.%m.%Y}.", reference=task.id)
    task.assignee_id = staff_id
    return await saved(db, actor, task)


async def saved(db, actor, task):
    await db.commit()
    return (await described(db, actor, select(Task).where(Task.tenant_id == actor.tenant_id, Task.id == task.id)))[0]
