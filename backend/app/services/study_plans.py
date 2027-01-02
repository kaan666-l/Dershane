"""From repeated wrong answers to approved work, and from the next exams to the change.

A topic is compared only with itself, in the exams that asked it. An exam that did not ask it says nothing about it.
"""
from datetime import date, datetime, time, timedelta, timezone
from typing import NamedTuple

from fastapi import HTTPException
from sqlalchemy import and_, select
from sqlalchemy.exc import IntegrityError

from ..core.config import APP_TZ
from ..guidance.models import PracticeExam
from ..guidance.services import NEWEST_FIRST
from ..models import User, UserRole
from ..models.homework import HomeworkSubmission
from ..models.study_plan import StudyPlan as Plan
from .exam_files import SEPARATOR, fold
from .exam_layouts import WHOLE
from .names import full_name
from .notification_service import notify
from .staff_scope import limit

RECENT = 5  # Exams that are looked at.
SPAN = timedelta(days=365)  # Older results than this, counted from the newest one, belong to another school year.
LISTED = 8
PLANNERS = (UserRole.MUDUR, UserRole.OGRETMEN, UserRole.OGRENCI_KOCU)  # The roles that give homework.
COUNTS = ("correct", "wrong", "blank")
WHOLE_LESSON = fold(SEPARATOR + WHOLE)
GOING = "Bu konu için süren bir çalışma var. Listeyi yenileyin."
FINISHED = "Bu konudaki çalışma tamamlandı. Yeni öneri için bu konunun sorulduğu sonraki denemeyi bekleyin."


class Sat(NamedTuple):
    day: date
    topics: dict  # {key: counts}


def sat(day, rows):
    """One exam. Rows of the same topic are added up, so an exam never counts twice for a topic."""
    topics = {}
    for row in rows:
        total = topics.setdefault(fold(row["topic"]), dict(topic=row["topic"], correct=0, wrong=0, blank=0))
        for name in COUNTS:
            total[name] += row[name]
    return Sat(day, topics)


def recent(exams):
    return [exam for exam in exams[:RECENT] if exams[0].day - exam.day <= SPAN]


def answers(exams, key):
    """The topic added up over the exams that asked it, or None."""
    asked = [exam.topics[key] for exam in exams if key in exam.topics]
    if not asked:
        return None
    counts = {name: sum(row[name] for row in asked) for name in COUNTS}
    return dict(counts, exams=len(asked), questions=sum(counts.values()))


def named(exam):
    """A result for a whole lesson names no topic, so nothing can be suggested from it."""
    return [key for key in exam.topics if not key.endswith(WHOLE_LESSON)]


def repeated(exams):
    """{key: suggestion} for topics missed in at least two of the recent exams and in the newest one that asked them."""
    exams, asked = recent(exams), {}
    for exam in exams:
        for key in named(exam):
            asked.setdefault(key, []).append(exam.topics[key])
    result = {}
    for key, rows in asked.items():
        missed = [row for row in rows if row["wrong"] + row["blank"]]
        if len(missed) > 1 and missed[0] is rows[0]:
            total = answers(exams, key)
            # Blank answers ask for the subject to be taught first, wrong ones for more questions.
            result[key] = dict(total, topic=rows[0]["topic"], missed=len(missed), kind="study" if total["blank"] > total["wrong"] else "homework")
    return dict(sorted(result.items(), key=lambda item: (-item[1]["missed"], item[1]["correct"] / item[1]["questions"], item[0])))


async def exams_of(db, tenant, student):
    """Results of the institution, newest first. What the student uploaded alone is never used."""
    return [sat(day, rows) for day, rows in await db.execute(select(PracticeExam.exam_date, PracticeExam.topics).where(
        PracticeExam.tenant_id == tenant, PracticeExam.student_id == student).order_by(*NEWEST_FIRST))]


async def plans_of(db, tenant, student, exams):
    """Open plans first, then the newest. The exams between two plans for one topic belong to the earlier plan."""
    rows = await db.execute(select(Plan, User.first_name, User.last_name, HomeworkSubmission.status).join(
        User, and_(User.tenant_id == Plan.tenant_id, User.id == Plan.actor_id)).outerjoin(HomeworkSubmission, and_(
            HomeworkSubmission.tenant_id == Plan.tenant_id, HomeworkSubmission.homework_id == Plan.homework_id,
            HomeworkSubmission.student_id == Plan.student_id, HomeworkSubmission.is_deleted.is_(False))).where(
        Plan.tenant_id == tenant, Plan.student_id == student).order_by(Plan.created_at.desc(), Plan.id))
    result, until = [], {}
    for plan, first, last, homework in rows:
        # An exam held before or on the day of the approval cannot show its effect, even when it is entered later.
        began, end = plan.created_at.astimezone(APP_TZ).date(), until.get(plan.topic_key, date.max)
        until[plan.topic_key] = began
        later = [exam for exam in exams if began < exam.day <= end]
        result.append(dict(
            id=plan.id, topic=plan.topic, kind=plan.kind, note=plan.note, homework=homework, actor=full_name(first, last),
            created_at=plan.created_at, closed_at=plan.closed_at, outcome=plan.outcome, later=len(later),
            before=answers(recent([exam for exam in exams if exam.day <= began]), plan.topic_key), after=answers(later, plan.topic_key)))
    return sorted(result, key=lambda plan: plan["closed_at"] is not None)


def held(plans):
    """{key: reason} for topics that are not suggested now. Finished work waits for a later exam that asked the topic."""
    newest = {}
    for plan in plans:
        newest.setdefault(fold(plan["topic"]), plan)
    return {key: FINISHED if plan["closed_at"] else GOING for key, plan in newest.items()
            if not plan["closed_at"] or plan["outcome"] == "done" and plan["after"] is None}


async def view(db, actor, student, *, staff):
    exams = await exams_of(db, actor.tenant_id, student)
    plans = await plans_of(db, actor.tenant_id, student, exams)
    waiting = held(plans)
    return dict(plans=plans, manage=actor.role in PLANNERS, compared=sum(bool(named(exam)) for exam in recent(exams)),
                suggestions=[row for key, row in repeated(exams).items() if key not in waiting][:LISTED] if staff else [])


async def approve(db, actor, student, data, give):
    """give(title, text, due) writes the homework in this transaction and returns it."""
    tenant = actor.tenant_id
    # Saving and taking back an exam lock the same row, so the results cannot change until this is stored.
    if not await db.scalar(select(User.id).where(User.tenant_id == tenant, User.id == student, User.role == UserRole.OGRENCI,
                                                 User.is_active.is_(True), User.is_deleted.is_(False)).with_for_update()):
        raise HTTPException(404, "Aktif öğrenci bulunamadı.")
    key, exams = fold(data.topic), await exams_of(db, tenant, student)
    if reason := held(await plans_of(db, tenant, student, exams)).get(key):
        raise HTTPException(409, reason)
    found = repeated(exams).get(key)
    if found is None:
        raise HTTPException(409, "Deneme sonuçları değişti, bu konu artık önerilmiyor. Listeyi yenileyin.")
    plan = Plan(tenant_id=tenant, student_id=student, topic=found["topic"], topic_key=key, kind=data.kind, note=data.note, actor_id=actor.id)
    if data.kind == "homework":
        plan.homework_id = (await give(found["topic"], data.note, datetime.combine(data.due_on, time(23, 59), APP_TZ))).id
    else:
        await notify(db, tenant, "session", [student], "Yeni çalışma önerisi",
                     f"{found['topic']} için etüt öneriliyor. Deneme Analizi sayfasından etüt isteyebilirsiniz.")
    db.add(plan)
    try:
        await db.flush()
    except IntegrityError as exc:
        raise HTTPException(409, GOING) from exc
    return await saved(db, plan, exams)


async def close(db, actor, key, outcome):
    plan = await db.scalar(limit(select(Plan).where(Plan.tenant_id == actor.tenant_id, Plan.id == key), actor, Plan.student_id).with_for_update())
    if plan is None:
        raise HTTPException(404, "Çalışma bulunamadı. Listeyi yenileyin.")
    if plan.closed_at:
        raise HTTPException(409, "Bu çalışma daha önce kapatıldı. Listeyi yenileyin.")
    plan.closed_at, plan.closed_by, plan.outcome = datetime.now(timezone.utc), actor.id, outcome
    await db.flush()
    return await saved(db, plan, await exams_of(db, actor.tenant_id, plan.student_id))


async def saved(db, plan, exams):
    answer = next(row for row in await plans_of(db, plan.tenant_id, plan.student_id, exams) if row["id"] == plan.id)
    await db.commit()
    return answer
