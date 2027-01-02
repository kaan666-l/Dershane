"""Recurring classroom lessons in Istanbul local time."""
from datetime import date, datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import Time, and_, extract, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import SESSION
from ..dependencies import require_roles
from ..models import User, UserRole
from ..models.classroom import Classroom
from ..models.etut import ClassSchedule as Lesson, StudySession, StudySessionStatus, StudySessionStudent
from ..models.lesson_change import LessonChange
from ..models.user import StudentProfile
from ..schemas.attendance import LessonItem, LessonRow, RollSheet
from ..schemas.lesson_change import Affected, ChangeOptions, HourChange, LessonWeek
from ..schemas.responses import errors
from ..schemas.timetable import DraftInput, DraftState, NewDraft, Publish, Published, TimetablePreview, WeeklyLesson
from ..services import lesson_attendance, lesson_changes, planning, timetables
from ..services.attendance import member_join, participant_id
from ..services.lesson_days import not_over, valid_on
from ..services.staff_scope import require_class, today
from .parent import require_child

router = APIRouter(prefix="/class-schedules", tags=["Class schedules"], responses=errors(401, 403))
staff = require_roles([UserRole.MUDUR, UserRole.OGRETMEN])
manager = require_roles([UserRole.MUDUR])


class LessonOut(WeeklyLesson):
    id: UUID
    classroom: str
    teacher: str
    starts_on: date | None
    ends_on: date | None  # The first day without the lesson.


class CreatedLesson(BaseModel):
    id: UUID


async def class_of(db, actor, student_id):
    """The class of the student who asks, or of the child of the parent who asks."""
    if actor.role == UserRole.VELI:
        if not student_id:
            raise HTTPException(422, "Öğrenci seçin.")
        await require_child(db, actor, student_id)
    elif student_id and student_id != actor.id:
        raise HTTPException(403, "Yalnızca kendi programınızı görebilirsiniz.")
    return await db.scalar(select(Classroom.id).join(StudentProfile, planning.in_class(actor.tenant_id)).where(
        StudentProfile.user_id == (student_id or actor.id), StudentProfile.tenant_id == actor.tenant_id,
        StudentProfile.is_deleted.is_(False)).limit(1))


@router.get("/", response_model=list[LessonOut], responses=errors(422))
async def lessons(
    classroom_id: UUID | None = None, student_id: UUID | None = None,
    actor: User = Depends(require_roles([UserRole.MUDUR, UserRole.OGRETMEN, UserRole.OGRENCI, UserRole.VELI])),
    db: AsyncSession = SESSION,
):
    tenant = actor.tenant_id
    if actor.role in (UserRole.OGRENCI, UserRole.VELI):
        room = await class_of(db, actor, student_id)
        if classroom_id and classroom_id != room:
            raise HTTPException(403, "Bu sınıfa erişemezsiniz.")
        if not room:
            return []
        classroom_id = room
    query = select(Lesson, Classroom.name, User.first_name, User.last_name).join(
        Classroom, and_(Classroom.id == Lesson.classroom_id, Classroom.tenant_id == tenant,
                        Classroom.is_deleted.is_(False))).join(
        User, and_(User.id == Lesson.teacher_id, User.tenant_id == tenant,
                   User.is_deleted.is_(False))).where(
        Lesson.tenant_id == tenant, (valid_on if actor.role in (UserRole.OGRENCI, UserRole.VELI) else not_over)(today()))
    if actor.role == UserRole.OGRETMEN:
        query = query.where(Lesson.teacher_id == actor.id)
    if classroom_id:
        query = query.where(Lesson.classroom_id == classroom_id)
    rows = await db.execute(query.order_by(Lesson.day_of_week, Lesson.start_time, Classroom.name))
    return [dict(id=lesson.id, classroom=name, teacher=f"{first} {last}", starts_on=lesson.starts_on, ends_on=lesson.ends_on,
                 **WeeklyLesson.model_validate(lesson, from_attributes=True).model_dump())
            for lesson, name, first, last in rows]


@router.get("/week", response_model=LessonWeek, responses=errors(422))
async def lesson_week(
    day: date, student_id: UUID | None = None,
    actor: User = Depends(require_roles([UserRole.MUDUR, UserRole.OGRETMEN, UserRole.OGRENCI, UserRole.VELI])),
    db: AsyncSession = SESSION,
):
    """The week of this day as it will take place, with the changes of single days."""
    room = await class_of(db, actor, student_id) if actor.role in (UserRole.OGRENCI, UserRole.VELI) else None
    return await lesson_changes.week(db, actor, day, room)


@router.get("/affected", response_model=Affected)
async def affected_lessons(actor: User = Depends(manager), db: AsyncSession = SESSION):
    """What falls into the leave of a teacher and still waits for a decision."""
    return await lesson_changes.affected(db, actor.tenant_id)


@router.get("/{lesson_id}/days/{day}/options", response_model=ChangeOptions, responses=errors(404))
async def change_options(lesson_id: UUID, day: date, teacher_id: UUID | None = None, actor: User = Depends(manager), db: AsyncSession = SESSION):
    """Teachers who are free at that hour, and times at which the class and the teacher are free."""
    return await lesson_changes.options(db, actor.tenant_id, lesson_id, day, teacher_id)


@router.put("/{lesson_id}/days/{day}", status_code=204, responses=errors(400, 404, 409, 422))
async def change_hour(lesson_id: UUID, day: date, data: HourChange, actor: User = Depends(manager), db: AsyncSession = SESSION):
    """Changes this hour only. The same lesson of the other weeks stays as it is."""
    await lesson_changes.change(db, actor, lesson_id, day, data)


@router.delete("/{lesson_id}/days/{day}", status_code=204, responses=errors(404, 409))
async def restore_hour(lesson_id: UUID, day: date, actor: User = Depends(manager), db: AsyncSession = SESSION):
    await lesson_changes.restore(db, actor, lesson_id, day)


@router.get("/draft", response_model=DraftState)
async def timetable_draft(actor: User = Depends(manager), db: AsyncSession = SESSION):
    """The next timetable while it is being prepared. Only the manager ever sees it."""
    return await timetables.show(db, actor.tenant_id)


@router.post("/draft", response_model=DraftState, status_code=201, responses=errors(404, 409, 422))
async def start_draft(data: NewDraft, actor: User = Depends(manager), db: AsyncSession = SESSION):
    """A copy of the timetable of any week, or an empty draft."""
    return await timetables.start(db, actor, data.copy_of)


@router.put("/draft", response_model=DraftState, responses=errors(404, 409, 422))
async def write_draft(data: DraftInput, actor: User = Depends(manager), db: AsyncSession = SESSION):
    return await timetables.write(db, actor, data)


@router.delete("/draft", status_code=204, responses=errors(404))
async def discard_draft(actor: User = Depends(manager), db: AsyncSession = SESSION):
    await timetables.discard(db, actor.tenant_id)


@router.get("/draft/preview", response_model=TimetablePreview, responses=errors(400, 404))
async def preview_draft(starts_on: date, actor: User = Depends(manager), db: AsyncSession = SESSION):
    """What the draft changes from that day on, and what has to be settled before it can begin."""
    return await timetables.preview(db, actor.tenant_id, starts_on)


@router.post("/draft/publish", response_model=Published, responses=errors(400, 404, 409, 422))
async def publish_draft(data: Publish, actor: User = Depends(manager), db: AsyncSession = SESSION):
    return await timetables.publish(db, actor, data)


class TodayLesson(BaseModel):
    id: UUID
    subject: str
    classroom: str
    start_datetime: datetime
    end_datetime: datetime
    blocked: str | None


@router.get("/today", response_model=list[TodayLesson])
async def today_lessons(actor: User = Depends(require_roles([UserRole.OGRETMEN])),
                        db: AsyncSession = SESSION):
    """Öğretmenin yalnız kendi bugünkü sınıf dersleri."""
    return await planning.own_lessons(db, actor)


@router.get("/attendance", response_model=list[LessonRow])
async def lesson_rolls(day: date, actor: User = Depends(staff), db: AsyncSession = SESSION):
    """Students of every lesson on one day. Teachers see their own lessons."""
    return await lesson_attendance.load(db, actor, day)


@router.get("/attendance/sheets", response_model=list[RollSheet])
async def blank_rolls(day: date, days: int = Query(7, ge=1, le=7), actor: User = Depends(staff), db: AsyncSession = SESSION):
    """A list without marks for every class and day, for use on paper. Holidays and leaves are left out."""
    return await lesson_attendance.sheets(db, actor, day, days)


@router.put("/attendance", response_model=list[LessonRow], responses=errors(400, 404, 422))
async def mark_lessons(items: list[LessonItem] = Body(..., min_length=1, max_length=500), actor: User = Depends(staff),
                       db: AsyncSession = SESSION):
    return await lesson_attendance.save(db, actor, items)


@router.post("/", response_model=CreatedLesson, status_code=201, responses=errors(404, 409, 422))
async def add_lesson(data: WeeklyLesson, actor: User = Depends(staff), db: AsyncSession = SESSION):
    if actor.role == UserRole.OGRETMEN and data.teacher_id != actor.id:
        raise HTTPException(403, "Yalnızca kendi dersinizi ekleyebilirsiniz.")
    if actor.role == UserRole.OGRETMEN:
        await require_class(db, actor, data.classroom_id)
    if data.start_time >= data.end_time:
        raise HTTPException(422, "Ders bitişi başlangıçtan sonra olmalı.")
    tenant = actor.tenant_id
    teacher = await db.scalar(select(User.id).where(
        User.tenant_id == tenant, User.id == data.teacher_id, User.role == UserRole.OGRETMEN,
        User.is_active.is_(True), User.is_deleted.is_(False)).with_for_update())
    room = await db.scalar(select(Classroom.id).where(
        Classroom.tenant_id == tenant, Classroom.id == data.classroom_id, Classroom.is_deleted.is_(False)
    ).with_for_update())
    if not teacher or not room:
        raise HTTPException(404, "Öğretmen veya derslik bulunamadı.")
    if await db.scalar(select(Lesson.id).where(
        Lesson.tenant_id == tenant, not_over(today()), Lesson.day_of_week == data.day_of_week,
        or_(Lesson.teacher_id == teacher, Lesson.classroom_id == room),
        Lesson.start_time < data.end_time, Lesson.end_time > data.start_time,
    ).limit(1)):
        raise HTTPException(409, "Öğretmen veya derslik bu saatte dolu.")
    start = func.timezone("Europe/Istanbul", StudySession.start_datetime)
    end = func.timezone("Europe/Istanbul", StudySession.end_datetime)
    members = select(StudentProfile.user_id).where(
        StudentProfile.tenant_id == tenant, StudentProfile.classroom_id == room,
        StudentProfile.is_deleted.is_(False))
    busy = select(StudySession.id).outerjoin(StudySessionStudent, member_join).where(
        StudySession.tenant_id == tenant, StudySession.is_deleted.is_(False),
        StudySession.status != StudySessionStatus.CANCELLED, StudySession.end_datetime > datetime.now(timezone.utc),
        or_(StudySession.teacher_id == teacher, StudySession.classroom_id == room, participant_id.in_(members)),
        extract("isodow", start) == data.day_of_week + 1,
        start.cast(Time) < data.end_time, end.cast(Time) > data.start_time)
    if await db.scalar(busy.limit(1)):
        raise HTTPException(409, "Planlanmış bir etüt veya görüşmeyle çakışıyor.")
    start, end = (func.timezone("Europe/Istanbul", moment) for moment in (LessonChange.start_datetime, LessonChange.end_datetime))
    if await db.scalar(select(LessonChange.id).join(Lesson, Lesson.id == LessonChange.lesson_id).where(
        LessonChange.tenant_id == tenant, Lesson.tenant_id == tenant, LessonChange.end_datetime > datetime.now(timezone.utc),
        or_(LessonChange.teacher_id == teacher, Lesson.classroom_id == room), extract("isodow", start) == data.day_of_week + 1,
        start.cast(Time) < data.end_time, end.cast(Time) > data.start_time).limit(1)):
        raise HTTPException(409, "Tek günlük bir ders değişikliğiyle çakışıyor.")
    lesson = Lesson(tenant_id=tenant, **data.model_dump())
    db.add(lesson)
    await db.commit()
    return {"id": lesson.id}


@router.delete("/{lesson_id}", status_code=204, responses=errors(404))
async def remove_lesson(lesson_id: UUID, actor: User = Depends(staff), db: AsyncSession = SESSION):
    """Takes the lesson out of the timetable. The hours that were held before stay in the calendar and in the rolls."""
    query = select(Lesson).where(Lesson.id == lesson_id, Lesson.tenant_id == actor.tenant_id, not_over(today()))
    if actor.role == UserRole.OGRETMEN:
        query = query.where(Lesson.teacher_id == actor.id)
    # The class first, as everywhere. Otherwise this could wait for a new timetable that waits for this lesson.
    room = query.with_only_columns(Lesson.classroom_id).scalar_subquery()
    await db.execute(select(Classroom.id).where(Classroom.tenant_id == actor.tenant_id, Classroom.id == room).with_for_update())
    lesson = await db.scalar(query.with_for_update())
    if not lesson:
        raise HTTPException(404, "Ders bulunamadı.")
    await timetables.leave(db, lesson)
    await db.commit()
