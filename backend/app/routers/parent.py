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
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.database import get_db_session
from backend.app.dependencies import require_roles
from backend.app.models import User, UserRole
from backend.app.models.user import StudentParent
from backend.app.models.etut import StudySession

router = APIRouter(prefix="/parent", tags=["Parent Portal"])


class ChildOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    first_name: str
    last_name: str
    email: str


@router.get("/my-children", response_model=list[ChildOut])
async def get_my_children(
    current_user: User = Depends(require_roles([UserRole.VELI])),
    db: AsyncSession = Depends(get_db_session),
):
    """
    Sisteme giriş yapan velinin, `StudentParent` bağıyla kendisine bağlanmış 
    olan çocuklarını (öğrencilerini) listeler.
    """
    # 1) Veliye bağlı öğrenci ID'lerini bul
    stmt = select(StudentParent.student_id).where(StudentParent.parent_id == current_user.id)
    result = await db.execute(stmt)
    student_ids = result.scalars().all()

    if not student_ids:
        return []

    # 2) Öğrenci detaylarını çek
    students_stmt = select(User).where(User.id.in_(student_ids), User.role == UserRole.OGRENCI)
    students_result = await db.execute(students_stmt)
    children = students_result.scalars().all()

    return children


@router.get("/child-sessions/{student_id}")
async def get_child_study_sessions(
    student_id: uuid.UUID,
    current_user: User = Depends(require_roles([UserRole.VELI])),
    db: AsyncSession = Depends(get_db_session),
):
    """
    Velinin, sadece kendi çocuğuna (student_id) ait olan etüt seanslarını 
    görmesini sağlar.
    """
    # 1) Bu öğrenci gerçekten bu velinin çocuğu mu?
    link_check = await db.execute(
        select(StudentParent).where(
            StudentParent.parent_id == current_user.id,
            StudentParent.student_id == student_id,
        )
    )
    if not link_check.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Bu öğrenciyi görüntüleme yetkiniz yok (veli-öğrenci bağı bulunamadı).",
        )

    # 2) Öğrencinin doğrudan kendi ID'si ile eşleşen etüt seanslarını getir
    sessions_stmt = select(StudySession).where(StudySession.student_id == student_id)
    result = await db.execute(sessions_stmt)
    sessions = result.scalars().all()

    sessions_list = []
    for session in sessions:
        sessions_list.append({
            "session_id": session.id,
            "title": getattr(session, "title", "Birebir Etüt"), # Varsa title, yoksa varsayılan
            "subject": session.subject,
            "start_datetime": session.start_datetime,
            "end_datetime": session.end_datetime,
            "classroom_id": session.classroom_id,
            "status": session.status,
        })

    return {"student_id": student_id, "sessions": sessions_list}