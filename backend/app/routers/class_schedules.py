"""Recurring classroom lessons in Istanbul local time."""
from datetime import date, datetime, time, timezone
from uuid import UUID

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import Time, and_, extract, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import SESSION
from ..dependencies import require_roles
from ..models import User, UserRole
from ..models.classroom import Classroom
from ..models.etut import ClassSchedule as Lesson, StudySession, StudySessionStatus, StudySessionStudent
from ..models.user import StudentProfile
from ..schemas.attendance import LessonItem, LessonRow, RollSheet
from ..schemas.responses import errors
from ..services import lesson_attendance, planning
from ..services.attendance import member_join, participant_id
from ..services.staff_scope import require_class
from .parent import require_child

router = APIRouter(prefix="/class-schedules", tags=["Class schedules"], responses=errors(401, 403))
staff = require_roles([UserRole.MUDUR, UserRole.OGRETMEN])


class LessonInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    teacher_id: UUID
    classroom_id: UUID
    subject: str = Field(min_length=1, max_length=200)
    day_of_week: int = Field(ge=0, le=6)
    start_time: time
    end_time: time

    @field_validator("start_time", "end_time")
    @classmethod
    def local_time(cls, value):
        if value.tzinfo or value.second or value.microsecond:
            raise ValueError("Yerel saati HH:MM olarak girin.")
        return value


class LessonOut(LessonInput):
    id: UUID
    classroom: str
    teacher: str


class CreatedLesson(BaseModel):
    id: UUID


@router.get("/", response_model=list[LessonOut], responses=errors(422))
async def lessons(
    classroom_id: UUID | None = None, student_id: UUID | None = None,
    actor: User = Depends(require_roles([UserRole.MUDUR, UserRole.OGRETMEN, UserRole.OGRENCI, UserRole.VELI])),
    db: AsyncSession = SESSION,
):
    tenant = actor.tenant_id
    query = select(Lesson, Classroom.name, User.first_name, User.last_name).join(
        Classroom, and_(Classroom.id == Lesson.classroom_id, Classroom.tenant_id == tenant,
                        Classroom.is_deleted.is_(False))).join(
        User, and_(User.id == Lesson.teacher_id, User.tenant_id == tenant,
                   User.is_deleted.is_(False))).where(Lesson.tenant_id == tenant)
    if actor.role == UserRole.OGRETMEN:
        query = query.where(Lesson.teacher_id == actor.id)
    elif actor.role in (UserRole.OGRENCI, UserRole.VELI):
        if actor.role == UserRole.VELI:
            if not student_id:
                raise HTTPException(422, "Öğrenci seçin.")
            await require_child(db, actor, student_id)
        elif student_id and student_id != actor.id:
            raise HTTPException(403, "Yalnızca kendi programınızı görebilirsiniz.")
        room = await db.scalar(select(Classroom.id).join(StudentProfile, planning.in_class(tenant)).where(
            StudentProfile.user_id == (student_id or actor.id), StudentProfile.tenant_id == tenant,
            StudentProfile.is_deleted.is_(False)).limit(1))
        if classroom_id and classroom_id != room:
            raise HTTPException(403, "Bu sınıfa erişemezsiniz.")
        if not room:
            return []
        classroom_id = room
    if classroom_id:
        query = query.where(Lesson.classroom_id == classroom_id)
    rows = await db.execute(query.order_by(Lesson.day_of_week, Lesson.start_time, Classroom.name))
    return [dict(id=lesson.id, classroom=name, teacher=f"{first} {last}",
                 **LessonInput.model_validate(lesson, from_attributes=True).model_dump())
            for lesson, name, first, last in rows]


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
async def add_lesson(data: LessonInput, actor: User = Depends(staff), db: AsyncSession = SESSION):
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
        Lesson.tenant_id == tenant, Lesson.day_of_week == data.day_of_week,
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
    lesson = Lesson(tenant_id=tenant, **data.model_dump())
    db.add(lesson)
    await db.commit()
    return {"id": lesson.id}


@router.delete("/{lesson_id}", status_code=204, responses=errors(404))
async def remove_lesson(lesson_id: UUID, actor: User = Depends(staff), db: AsyncSession = SESSION):
    query = select(Lesson).where(Lesson.id == lesson_id, Lesson.tenant_id == actor.tenant_id)
    if actor.role == UserRole.OGRETMEN:
        query = query.where(Lesson.teacher_id == actor.id)
    lesson = await db.scalar(query.with_for_update())
    if not lesson:
        raise HTTPException(404, "Ders bulunamadı.")
    await db.delete(lesson)
    await db.commit()
