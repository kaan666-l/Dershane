"""Daily figures for the institution manager."""
from datetime import date

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import SESSION
from ..dependencies import require_roles
from ..models import User, UserRole
from ..schemas.responses import Timestamp, errors
from ..schemas.study import CalendarItem, CalendarTeacher, PendingSession, RoomOption
from ..services import lesson_attendance, planning

router = APIRouter(prefix="/dashboard", tags=["Dashboard"], responses=errors(401, 403))
manager = require_roles([UserRole.MUDUR])


class AttendanceDay(BaseModel):
    day: date
    attended: int
    absent: int
    excused: int
    unmarked: int
    total: int
    students: int
    students_attended: int
    rate: float | None


class NewRequest(PendingSession):
    created_at: Timestamp


class PendingSummary(BaseModel):
    count: int
    latest: list[NewRequest]


class SessionSummary(BaseModel):
    planned: int
    active: int
    people: int
    capacity: int
    added_today: int


class LiveCount(BaseModel):
    lessons: int
    sessions: int


class RoomState(RoomOption):
    busy: bool
    people: int
    subject: str | None
    until: str | None
    planned: int


class HomeworkSummary(BaseModel):
    overdue: int
    submitted_today: int


class DailyOverview(BaseModel):
    day: date
    updated_at: Timestamp
    has_lessons: bool
    attendance: AttendanceDay
    trend: list[AttendanceDay]
    lessons: list[AttendanceDay]  # Haftalık dersler, aynı yedi gün.
    pending: PendingSummary
    sessions: SessionSummary
    live: LiveCount
    rooms: list[RoomState]
    flow: list[CalendarItem]
    homework: HomeworkSummary
    teachers: list[CalendarTeacher]


@router.get("/", response_model=DailyOverview)
async def daily_overview(actor: User = Depends(manager), db: AsyncSession = SESSION):
    data = await planning.dashboard(db, actor)
    return dict(data, lessons=await lesson_attendance.trend(db, actor, data["day"]))


@router.get("/live", response_model=LiveCount)
async def live_count(actor: User = Depends(manager), db: AsyncSession = SESSION):
    return await planning.live(db, actor.tenant_id)
