"""
Derslik Yönetimi (`app/routers/classrooms.py`)
================================================================
"""

from __future__ import annotations

import uuid
from typing import List

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import get_db_session
from ..dependencies import require_roles
from ..models import User, UserRole
from ..models.classroom import Classroom
from ..schemas.classroom import ClassroomCreate, ClassroomOut
from ..schemas.responses import errors

router = APIRouter(prefix="/classrooms", tags=["Classrooms"], responses=errors(401, 403))


@router.post("/", response_model=ClassroomOut, status_code=status.HTTP_201_CREATED, responses=errors(400))
async def create_classroom(
    payload: ClassroomCreate,
    current_user: User = Depends(require_roles([UserRole.MUDUR])),
    db: AsyncSession = Depends(get_db_session),
):
    """Sadece Müdür yeni derslik ekleyebilir."""
    existing = (
        await db.execute(
            select(Classroom).where(
                Classroom.tenant_id == current_user.tenant_id,
                Classroom.name == payload.name,
                Classroom.is_deleted == False
            )
        )
    ).scalar_one_or_none()

    if existing:
        raise HTTPException(status_code=400, detail="Bu isimde bir derslik zaten mevcut.")

    classroom = Classroom(
        tenant_id=current_user.tenant_id,
        name=payload.name,
        capacity=payload.capacity,
        grade_level=payload.grade_level
    )
    db.add(classroom)
    await db.commit()
    await db.refresh(classroom)
    return classroom


@router.get("/", response_model=List[ClassroomOut])
async def list_classrooms(
    current_user: User = Depends(require_roles([UserRole.MUDUR, UserRole.OGRENCI_KOCU, UserRole.OGRETMEN])),
    db: AsyncSession = Depends(get_db_session),
):
    """Kurumdaki aktif derslikleri listeler."""
    result = await db.execute(
        select(Classroom).where(
            Classroom.tenant_id == current_user.tenant_id,
            Classroom.is_deleted == False
        )
    )
    return result.scalars().all()