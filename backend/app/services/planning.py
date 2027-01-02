"""Manager calendar and daily overview. Every figure is counted from stored rows on Istanbul days."""
from collections import Counter, defaultdict
from datetime import datetime, time, timedelta

from sqlalchemy import and_, func, or_, select

from ..models import User, UserRole
from ..models.classroom import Classroom
from ..models.etut import ClassSchedule as Lesson, StudySession as Session, StudySessionStatus as State, StudySessionStudent as Member
from ..models.homework import Homework, HomeworkStatus, HomeworkSubmission as Submission
from ..models.user import StudentProfile, TeacherProfile
from ..schemas.institution import Hours, preferences
from .attendance import LEGACY, member_join, participant_id, roster_query
from .study_assignment import active_users, pending_query
from .study_calendar import ISTANBUL, calendar_data, conflict, official_days

STATES = {State.PENDING: "pending", State.CONFIRMED: "confirmed", State.COMPLETED: "completed", State.ABSENT: "completed"}
TREND_DAYS = 7


def full_name(first, last):
    return f"{first} {last}".strip()


def day_start(day):
    return datetime.combine(day, time.min, ISTANBUL)


def profile_join(tenant):
    return and_(TeacherProfile.user_id == User.id, TeacherProfile.tenant_id == tenant,
                TeacherProfile.is_deleted.is_(False))


def room_join(column, tenant):
    return and_(Classroom.id == column, Classroom.tenant_id == tenant, Classroom.is_deleted.is_(False))


def in_class(tenant):
    """Joins a student's profile with the class. Without a registered class the typed name decides, as in staff_scope."""
    return and_(Classroom.tenant_id == tenant, Classroom.is_deleted.is_(False), or_(
        StudentProfile.classroom_id == Classroom.id,
        and_(StudentProfile.classroom_id.is_(None), StudentProfile.class_branch == Classroom.name)))


async def timeline(db, tenant, first_day, days):
    """Expand weekly lessons to dates and merge them with sessions. The query count does not grow with rows."""
    first, last = day_start(first_day), day_start(first_day + timedelta(days=days))
    lessons = (await db.execute(
        select(Lesson, Classroom.name, Classroom.capacity, User.first_name, User.last_name, TeacherProfile.branch)
        .select_from(Lesson).join(Classroom, room_join(Lesson.classroom_id, tenant))
        .join(User, and_(User.id == Lesson.teacher_id, User.tenant_id == tenant, User.is_deleted.is_(False)))
        .outerjoin(TeacherProfile, profile_join(tenant)).where(Lesson.tenant_id == tenant))).all()
    planned = (Session.tenant_id == tenant, Session.is_deleted.is_(False), Session.status != State.CANCELLED,
               Session.start_datetime >= first, Session.start_datetime < last)
    sessions = (await db.execute(
        select(Session, Classroom.name, Classroom.capacity, User.first_name, User.last_name, TeacherProfile.branch)
        .select_from(Session).join(User, and_(User.id == Session.teacher_id, User.tenant_id == tenant))
        .outerjoin(TeacherProfile, profile_join(tenant))
        .outerjoin(Classroom, room_join(Session.classroom_id, tenant)).where(*planned))).all()
    people, marked = defaultdict(list), set()
    for session_id, mark, student, *names, branch, room in await db.execute(
        select(Session.id, Member.attendance_status, User.id, User.first_name, User.last_name,
               StudentProfile.class_branch, StudentProfile.classroom_id)
        .select_from(Session).outerjoin(Member, member_join)
        .join(User, and_(User.id == participant_id, User.tenant_id == tenant))
        .outerjoin(StudentProfile, and_(StudentProfile.user_id == User.id, StudentProfile.tenant_id == tenant,
                                        StudentProfile.is_deleted.is_(False)))
        .where(*planned).order_by(User.first_name, User.last_name)
    ):
        people[session_id].append(dict(id=student, name=full_name(*names), class_branch=branch, room_id=room))
        if mark:
            marked.add(session_id)
    enrolled = dict((await db.execute(
        select(Classroom.id, func.count()).select_from(StudentProfile).join(Classroom, in_class(tenant))
        .join(User, User.id == StudentProfile.user_id)
        .where(StudentProfile.tenant_id == tenant, StudentProfile.is_deleted.is_(False), *active_users(tenant, UserRole.OGRENCI))
        .group_by(Classroom.id))).all())
    staff = (await db.execute(
        select(User.id, User.first_name, User.last_name, User.role, TeacherProfile.branch)
        .select_from(User).outerjoin(TeacherProfile, profile_join(tenant))
        .where(User.tenant_id == tenant, User.is_active.is_(True), User.is_deleted.is_(False),
               User.role.in_([UserRole.OGRETMEN, UserRole.OGRENCI_KOCU]))
        .order_by(User.first_name, User.last_name))).all()
    busy = {row[0].teacher_id for row in (*lessons, *sessions)}
    windows, closed, leaves = await calendar_data(db, tenant, busy | {row.id for row in staff}, first, last)

    def item(row, start, end, **extra):
        record, room, capacity, first_name, last_name, branch = row
        start, end = start.astimezone(ISTANBUL), end.astimezone(ISTANBUL)
        return dict(
            day=start.date(), start=start.strftime("%H:%M"), end=end.strftime("%H:%M"),
            start_datetime=start, end_datetime=end, subject=record.subject,
            teacher_id=record.teacher_id, teacher=full_name(first_name, last_name), branch=branch,
            room_id=record.classroom_id if room else None, room=room, capacity=capacity,
            blocked=conflict(start, end, closed + leaves[record.teacher_id], []), **extra)

    now = datetime.now(ISTANBUL)
    items = []
    for offset in range(days):
        day = first_day + timedelta(days=offset)
        for row in lessons:
            lesson = row[0]
            if lesson.day_of_week == day.weekday():
                items.append(item(
                    row, datetime.combine(day, lesson.start_time, ISTANBUL),
                    datetime.combine(day, lesson.end_time, ISTANBUL),
                    id=f"{lesson.id}:{day}", kind="lesson", state="lesson", topic=None, coaching=False, movable=False,
                    students=[], people=enrolled.get(lesson.classroom_id, 0), class_ids=[lesson.classroom_id]))
    for row in sessions:
        session = row[0]
        members = people[session.id]
        items.append(item(
            row, session.start_datetime, session.end_datetime,
            id=str(session.id), kind="session", state=STATES[session.status], topic=session.notes,
            coaching=session.is_coaching, people=len(members),
            students=[{key: member[key] for key in ("id", "name", "class_branch")} for member in members],
            class_ids=list({session.classroom_id, *(member["room_id"] for member in members)} - {None}),
            movable=(session.status in (State.PENDING, State.CONFIRMED) and session.start_datetime > now
                     and not session.attendance_status and session.id not in marked)))
    items.sort(key=lambda i: (i["start_datetime"], i["end_datetime"], i["subject"], i["id"]))
    teachers = [dict(id=row.id, name=full_name(row.first_name, row.last_name), branch=row.branch,
                     coach=row.role == UserRole.OGRENCI_KOCU, has_hours=bool(windows.get(row.id))) for row in staff]
    return items, teachers, closed, bool(lessons)


async def own_lessons(db, actor):
    """Today's classroom lessons of one teacher. `blocked` names the holiday or leave that closes the lesson."""
    tenant = actor.tenant_id
    today = datetime.now(ISTANBUL).date()
    rows = (await db.execute(
        select(Lesson, Classroom.name).join(Classroom, room_join(Lesson.classroom_id, tenant))
        .where(Lesson.tenant_id == tenant, Lesson.teacher_id == actor.id, Lesson.day_of_week == today.weekday())
        .order_by(Lesson.start_time, Lesson.id))).all()
    _, closed, leaves = await calendar_data(
        db, tenant, {actor.id}, day_start(today), day_start(today + timedelta(days=1)))
    result = []
    for lesson, room in rows:
        start = datetime.combine(today, lesson.start_time, ISTANBUL)
        end = datetime.combine(today, lesson.end_time, ISTANBUL)
        result.append(dict(id=lesson.id, subject=lesson.subject, classroom=room, start_datetime=start, end_datetime=end,
                           blocked=conflict(start, end, closed + leaves[actor.id], [])))
    return result


def day_notes(first_day, days, closures):
    """Holidays shown in the calendar header."""
    notes = []
    for offset in range(days):
        day = first_day + timedelta(days=offset)
        if name := official_days(day.year, "public").get(day):
            notes.append(dict(day=day, text=f"Resmî tatil · {name}"))
        elif name := official_days(day.year, "half_day").get(day):
            notes.append(dict(day=day, text=f"13:00 sonrası tatil · {name}"))
        start, end = day_start(day), day_start(day + timedelta(days=1))
        notes.extend(dict(day=day, text=reason) for left, right, reason in closures if left < end and right > start)
    return notes


async def calendar(db, tenant, first_day, days):
    items, teachers, closures, has_lessons = await timeline(db, tenant, first_day, days)
    rooms = (await db.execute(select(Classroom.id, Classroom.name, Classroom.capacity).where(
        Classroom.tenant_id == tenant, Classroom.is_deleted.is_(False)).order_by(Classroom.name))).mappings().all()
    prefs = await preferences(db, tenant)
    return dict(items=items, teachers=teachers, rooms=rooms, notes=day_notes(first_day, days, closures),
                has_lessons=has_lessons, hours=Hours(**prefs["hours"]) if "hours" in prefs else None)


def held(items):
    """Planned work that takes place: no pending request and no lesson closed by a holiday or leave."""
    return [i for i in items if i["state"] != "pending" and not i["blocked"]]


def running(items, now):
    return [i for i in held(items) if i["start_datetime"] <= now < i["end_datetime"]]


async def live(db, tenant):
    now = datetime.now(ISTANBUL)
    kinds = Counter(i["kind"] for i in running((await timeline(db, tenant, now.date(), 1))[0], now))
    return dict(lessons=kinds["lesson"], sessions=kinds["session"])


def daily_counts(rows, first):
    """Figures of each day from (day, student, mark). A missing mark is None.

    Rate is present or late over present, late and absent. Excused and unmarked rows are only counted.
    `students` and `students_attended` count each student once a day, however many hours they are in.
    """
    counts = {first + timedelta(days=i): Counter() for i in range(TREND_DAYS)}
    listed, came = defaultdict(set), defaultdict(set)
    for day, student, mark in rows:
        counts[day][mark or "unmarked"] += 1
        listed[day].add(student)
        if mark in ("present", "late"):
            came[day].add(student)
    result = []
    for day, marks in counts.items():
        attended = marks["present"] + marks["late"]
        judged = attended + marks["absent"]
        result.append(dict(day=day, attended=attended, absent=marks["absent"], excused=marks["excused"],
                           unmarked=marks["unmarked"], total=marks.total(),
                           students=len(listed[day]), students_attended=len(came[day]),
                           rate=round(100 * attended / judged, 1) if judged else None))
    return result


async def attendance_trend(db, actor, today):
    """Figures of the study sessions and meetings. The lessons have their own in lesson_attendance.trend."""
    first = today - timedelta(days=TREND_DAYS - 1)
    rows = await db.execute(roster_query(actor).with_only_columns(
        Session.start_datetime, Session.status, Session.student_id, Session.attendance_status, Member.attendance_status,
        participant_id,
    ).where(Session.start_datetime >= day_start(first), Session.start_datetime < day_start(today + timedelta(days=1))))
    return daily_counts([(start.astimezone(ISTANBUL).date(), student, (own or LEGACY.get(state)) if single else member)
                         for start, state, single, own, member, student in rows], first)


async def dashboard(db, actor):
    tenant = actor.tenant_id
    now = datetime.now(ISTANBUL)
    today = now.date()
    begin, end = day_start(today), day_start(today + timedelta(days=1))
    items, teachers, _, has_lessons = await timeline(db, tenant, today, 1)
    active = running(items, now)
    sessions = [i for i in held(items) if i["kind"] == "session"]
    seated = [i for i in sessions if i["capacity"]]
    trend = await attendance_trend(db, actor, today)
    pending = (await db.execute(pending_query(tenant).add_columns(Session.created_at)
                                .order_by(Session.created_at.desc(), Session.id))).mappings().all()
    added = await db.scalar(select(func.count()).select_from(Session).where(
        Session.tenant_id == tenant, Session.is_deleted.is_(False), Session.status != State.CANCELLED,
        Session.created_at >= begin, Session.created_at < end))
    overdue = and_(Homework.due_date < now, Submission.submitted_at.is_(None), Submission.status != HomeworkStatus.COMPLETED)
    delivered = and_(Submission.submitted_at >= begin, Submission.submitted_at < end)
    homework = (await db.execute(
        select(func.count().filter(overdue).label("overdue"), func.count().filter(delivered).label("submitted_today"))
        .select_from(Submission).join(Homework, Homework.id == Submission.homework_id)
        .join(User, User.id == Submission.student_id)
        .where(Submission.tenant_id == tenant, Submission.is_deleted.is_(False), Homework.tenant_id == tenant,
               Homework.is_deleted.is_(False), or_(overdue, delivered),
               *active_users(tenant, UserRole.OGRENCI)))).mappings().one()
    rooms = []
    for room_id, name, capacity in await db.execute(select(Classroom.id, Classroom.name, Classroom.capacity).where(
            Classroom.tenant_id == tenant, Classroom.is_deleted.is_(False)).order_by(Classroom.name)):
        current = [i for i in active if i["room_id"] == room_id]
        rooms.append(dict(id=room_id, name=name, capacity=capacity, busy=bool(current),
                          people=sum(i["people"] for i in current),
                          subject=current[0]["subject"] if current else None, until=current[0]["end"] if current else None,
                          planned=sum(i["room_id"] == room_id for i in held(items))))
    return dict(
        day=today, updated_at=now, has_lessons=has_lessons, attendance=trend[-1], trend=trend,
        pending=dict(count=len(pending), latest=pending[:3]),
        sessions=dict(planned=len(sessions), active=sum(i["kind"] == "session" for i in active),
                      people=sum(i["people"] for i in seated), capacity=sum(i["capacity"] for i in seated), added_today=added),
        live=dict(lessons=sum(i["kind"] == "lesson" for i in active), sessions=sum(i["kind"] == "session" for i in active)),
        rooms=rooms, flow=items, homework=homework,
        teachers=[teacher for teacher in teachers if not teacher["coach"]],
    )
