"""
Veli Paneli Yönetimi (`app/routers/parent.py`)
================================================================
Sadece VELI rolündeki kullanıcıların, kendi çocuklarının (öğrencilerinin)
derslerini, programlarını ve devam raporlarını güvenle takip etmesini sağlar.
"""

from __future__ import annotations

import uuid
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.database import SESSION
from backend.app.dependencies import require_roles
from backend.app.models import User, UserRole
from backend.app.models.user import StudentParent, StudentProfile
from backend.app.models.classroom import Classroom
from backend.app.models.etut import StudySession, StudySessionStatus, StudySessionStudent
from backend.app.schemas.attendance import Mark
from backend.app.schemas.responses import Timestamp, errors
from backend.app.services.attendance import LEGACY, member_join, participant_id
from backend.app.services.parent_rights import rights


def linked_children(parent, *, money=False):
    return select(User).join(StudentParent, StudentParent.student_id == User.id).where(
        *rights(parent.tenant_id, money=money), StudentParent.parent_id == parent.id,
        User.tenant_id == parent.tenant_id, User.role == UserRole.OGRENCI, User.is_deleted.is_(False),
    )


async def require_child(db, parent, student_id, *, money=False):
    child = await db.scalar(linked_children(parent, money=money).with_only_columns(User.id).where(User.id == student_id))
    if not child:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Bu öğrencinin kayıtlarını görme yetkiniz yok.")


router = APIRouter(prefix="/parent", tags=["Parent Portal"], responses=errors(401, 403))


class ChildOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    first_name: str
    last_name: str
    email: str
    phone: str | None
    is_active: bool
    class_branch: str | None
    classroom_name: str | None
    target_university: str | None
    target_department: str | None
    guardian: bool
    payer: bool


class ChildSession(BaseModel):
    session_id: uuid.UUID
    title: str
    subject: str
    is_coaching: bool
    start_datetime: Timestamp
    end_datetime: Timestamp
    classroom_id: uuid.UUID | None
    classroom_name: str | None
    status: StudySessionStatus
    attendance_status: Mark | None


class ChildSessions(BaseModel):
    student_id: uuid.UUID
    sessions: list[ChildSession]


@router.get("/my-children", response_model=list[ChildOut])
async def get_my_children(
    current_user: User = Depends(require_roles([UserRole.VELI])),
    db: AsyncSession = SESSION,
):
    """
    Sisteme giriş yapan velinin, `StudentParent` bağıyla kendisine bağlanmış 
    olan çocuklarını (öğrencilerini) listeler.
    """
    query = select(User).join(StudentParent, StudentParent.student_id == User.id).where(
        StudentParent.tenant_id == current_user.tenant_id, StudentParent.is_deleted.is_(False),
        StudentParent.parent_id == current_user.id, User.tenant_id == current_user.tenant_id,
        User.role == UserRole.OGRENCI, User.is_deleted.is_(False),
    ).outerjoin(StudentProfile, and_(
        StudentProfile.user_id == User.id, StudentProfile.tenant_id == current_user.tenant_id,
        StudentProfile.is_deleted.is_(False),
    )).outerjoin(Classroom, and_(
        Classroom.id == StudentProfile.classroom_id, Classroom.tenant_id == current_user.tenant_id,
        Classroom.is_deleted.is_(False),
    )).with_only_columns(
        Classroom.name.label("classroom_name"), User.id, User.first_name, User.last_name, User.email, User.phone, User.is_active,
        StudentProfile.class_branch, StudentProfile.target_university, StudentProfile.target_department,
        StudentParent.guardian, StudentParent.payer,
    ).order_by(User.first_name, User.id)
    # Who only pays gets the name, nothing else about the student.
    private = dict.fromkeys(("phone", "class_branch", "classroom_name", "target_university", "target_department"))
    return [dict(row) | ({} if row["guardian"] else private) for row in (await db.execute(query)).mappings()]


@router.get("/child-sessions/{student_id}", response_model=ChildSessions)
async def get_child_study_sessions(
    student_id: uuid.UUID,
    current_user: User = Depends(require_roles([UserRole.VELI])),
    db: AsyncSession = SESSION,
):
    """
    Velinin, sadece kendi çocuğuna (student_id) ait olan etüt seanslarını 
    görmesini sağlar.
    """
    await require_child(db, current_user, student_id)

    sessions_stmt = (
        select(StudySession, Classroom.name, StudySessionStudent.attendance_status).select_from(StudySession)
        .outerjoin(StudySessionStudent, member_join)
        .outerjoin(Classroom, and_(Classroom.tenant_id == current_user.tenant_id,
                                   Classroom.id == StudySession.classroom_id, Classroom.is_deleted.is_(False)))
        .where(StudySession.tenant_id == current_user.tenant_id, StudySession.is_deleted.is_(False),
               participant_id == student_id)
        .order_by(StudySession.start_datetime.desc())
    )
    sessions = await db.execute(sessions_stmt)

    sessions_list = []
    for session, classroom_name, member_mark in sessions:
        mark = (session.attendance_status or LEGACY.get(session.status)) if session.student_id else member_mark
        sessions_list.append({
            "session_id": session.id,
            "title": "Birebir Etüt" if session.student_id else "Grup Etüdü",
            "subject": session.subject,
            "is_coaching": session.is_coaching,
            "start_datetime": session.start_datetime,
            "end_datetime": session.end_datetime,
            "classroom_id": session.classroom_id,
            "classroom_name": classroom_name,
            "status": session.status,
            "attendance_status": mark,
        })

    return {"student_id": student_id, "sessions": sessions_list}