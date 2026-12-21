"""
Ödev ve Performans Takibi Yönetimi (`app/routers/homework.py`)
================================================================
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, status, BackgroundTasks
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import get_db_session
from ..dependencies import require_roles
from ..models import User, UserRole
from ..models.user import StudentParent, StudentProfile
from .parent import require_child
from ..models.homework import Homework, HomeworkSubmission, HomeworkStatus
from ..services.notification_service import dispatch_notification
from ..models.notification import NotificationType

router = APIRouter(prefix="/homeworks", tags=["Homework & Performance"])


# --- Pydantic Şemaları ---
class HomeworkCreate(BaseModel):
    title: str
    description: str
    due_date: datetime
    student_ids: Optional[List[uuid.UUID]] = None     # Bireysel öğrenci seçimi için
    classroom_id: Optional[uuid.UUID] = None    # Sınıfın tümüne atamak için (opsiyonel)


class HomeworkSubmissionUpdate(BaseModel):
    status: HomeworkStatus  # Öğretmen yapmayanları MISSING olarak işaretler


class HomeworkOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    teacher_id: uuid.UUID
    title: str
    description: str
    due_date: datetime
    created_at: datetime


class StudentHomeworkStatusOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    submission_id: uuid.UUID
    homework_id: uuid.UUID
    homework_title: str
    homework_description: str
    due_date: datetime
    status: HomeworkStatus


# --- Endpoint'ler ---

@router.post("/", response_model=HomeworkOut, status_code=status.HTTP_201_CREATED)
async def create_homework(
    payload: HomeworkCreate,
    current_user: User = Depends(require_roles([UserRole.MUDUR, UserRole.OGRETMEN, UserRole.OGRENCI_KOCU])),
    db: AsyncSession = Depends(get_db_session),
):
    """
    Öğretmen veya Müdür tarafından yeni bir ödev oluşturur. 
    İster `student_ids` ile bireysel, ister `classroom_id` ile tüm sınıfa atanabilir.
    """
    students = select(User.id).where(
        User.tenant_id == current_user.tenant_id, User.role == UserRole.OGRENCI,
        User.is_deleted.is_(False), User.is_active.is_(True),
    )
    target_student_ids = set(payload.student_ids or [])
    if target_student_ids:
        valid = await db.scalars(students.where(User.id.in_(target_student_ids)))
        if set(valid) != target_student_ids:
            raise HTTPException(404, "Aktif öğrenci bulunamadı.")
    if payload.classroom_id:
        members = students.join(StudentProfile, StudentProfile.user_id == User.id).where(
            StudentProfile.tenant_id == current_user.tenant_id,
            StudentProfile.is_deleted.is_(False), StudentProfile.classroom_id == payload.classroom_id,
        )
        target_student_ids.update(await db.scalars(members))

    if not target_student_ids:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Ödevin atanacağı en az bir öğrenci veya sınıf seçilmelidir.",
        )

    # 3. Ödev ana kaydını oluştur
    homework = Homework(
        tenant_id=current_user.tenant_id,
        teacher_id=current_user.id,
        title=payload.title,
        description=payload.description,
        due_date=payload.due_date,
    )
    db.add(homework)
    await db.flush()  # homework.id almak için

    # 4. Hedeflenen tüm öğrenciler için PENDING durumunda submission oluştur
    for student_id in target_student_ids:
        submission = HomeworkSubmission(
            tenant_id=current_user.tenant_id,
            homework_id=homework.id,
            student_id=student_id,
            status=HomeworkStatus.PENDING,
        )
        db.add(submission)

    await db.commit()
    await db.refresh(homework)
    return homework


@router.patch("/submissions/{submission_id}", status_code=status.HTTP_200_OK)
async def update_homework_submission_status(
    submission_id: uuid.UUID,
    payload: HomeworkSubmissionUpdate,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(require_roles([UserRole.MUDUR, UserRole.OGRETMEN, UserRole.OGRENCI_KOCU])),
    db: AsyncSession = Depends(get_db_session),
):
    """
    Öğretmenin ödev kontrolünde sadece yapmayanları (MISSING) işaretlemesi için uç nokta.
    Öğrenciye ve bağlı velilerine eş zamanlı bildirim / e-posta fırlatır.
    """
    result = await db.execute(
        select(HomeworkSubmission).where(HomeworkSubmission.id == submission_id,
                                         HomeworkSubmission.tenant_id == current_user.tenant_id,
                                         HomeworkSubmission.is_deleted.is_(False))
    )
    submission = result.scalar_one_or_none()

    if not submission:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Ödev takip kaydı bulunamadı.",
        )

    submission.status = payload.status

    # BİLDİRİM TETİKLEME: Eğer durum MISSING (Eksik/Yapılmadı) olarak işaretlendiyse
    if payload.status == HomeworkStatus.MISSING:
        hw_query = await db.execute(select(Homework).where(
            Homework.id == submission.homework_id, Homework.tenant_id == current_user.tenant_id,
            Homework.is_deleted.is_(False)))
        homework = hw_query.scalar_one_or_none()
        homework_title = homework.title if homework else "Ödev"

        # 1. ÖĞRENCİNİN KENDİ BİLGİLERİNİ ÇEK
        student_query = await db.execute(select(User).where(
            User.id == submission.student_id, User.tenant_id == current_user.tenant_id,
            User.role == UserRole.OGRENCI, User.is_active.is_(True), User.is_deleted.is_(False)))
        student = student_query.scalar_one_or_none()

        # 2. ÖĞRENCİYE BİLDİRİM & MAİL GÖNDER
        if student and student.email:
            await dispatch_notification(
                db=db,
                background_tasks=background_tasks,
                tenant_id=current_user.tenant_id,
                user_id=student.id,
                title="Ödev Teslim Edilmedi",
                message=f"'{homework_title}' başlıklı ödeviniz eksik/yapılmadı olarak işaretlendi.",
                notification_type=NotificationType.HOMEWORK_MISSING,
                reference_id=submission.homework_id,
                reference_type="HOMEWORK",
                send_email=True,
                user_email=student.email
            )

        # 3. BAĞLI VELİLERİ BUL VE ONLARA DA HABER UÇUR
        parents_query = await db.execute(
            select(User)
            .join(StudentParent, StudentParent.parent_id == User.id)
            .where(StudentParent.student_id == submission.student_id,
                   StudentParent.tenant_id == current_user.tenant_id, StudentParent.is_deleted.is_(False),
                   User.tenant_id == current_user.tenant_id, User.role == UserRole.VELI,
                   User.is_active.is_(True), User.is_deleted.is_(False))
        )
        parents = parents_query.scalars().all()

        for parent in parents:
            if parent.email:
                await dispatch_notification(
                    db=db,
                    background_tasks=background_tasks,
                    tenant_id=current_user.tenant_id,
                    user_id=parent.id,
                    title="Öğrenci Ödev Takibi: Eksik Ödev",
                    message=f"Öğrencinizin '{homework_title}' başlıklı ödevi eksik/yapılmadı olarak işaretlendi.",
                    notification_type=NotificationType.HOMEWORK_MISSING,
                    reference_id=submission.homework_id,
                    reference_type="HOMEWORK",
                    send_email=True,
                    user_email=parent.email
                )

    await db.commit()

    return {"status": "success", "message": "Ödev durumu ve bildirim zinciri güncellendi.", "new_status": submission.status}


@router.get("/student/{student_id}", response_model=List[StudentHomeworkStatusOut])
async def get_student_homeworks(
    student_id: uuid.UUID,
    current_user: User = Depends(require_roles([UserRole.VELI, UserRole.MUDUR, UserRole.OGRETMEN,
                                                UserRole.OGRENCI_KOCU, UserRole.OGRENCI])),
    db: AsyncSession = Depends(get_db_session),
):
    if current_user.role == UserRole.VELI:
        await require_child(db, current_user, student_id)
    if current_user.role == UserRole.OGRENCI and student_id != current_user.id:
        raise HTTPException(403, "Yalnızca kendi ödevlerinizi görebilirsiniz.")

    stmt = (
        select(HomeworkSubmission, Homework)
        .join(Homework, HomeworkSubmission.homework_id == Homework.id)
        .where(HomeworkSubmission.student_id == student_id,
               HomeworkSubmission.tenant_id == current_user.tenant_id,
               Homework.tenant_id == current_user.tenant_id,
               HomeworkSubmission.is_deleted.is_(False), Homework.is_deleted.is_(False))
        .order_by(Homework.due_date.desc())
    )
    result = await db.execute(stmt)
    rows = result.all()

    response_list = []
    for sub, hw in rows:
        response_list.append({
            "submission_id": sub.id,
            "homework_id": hw.id,
            "homework_title": hw.title,
            "homework_description": hw.description,
            "due_date": hw.due_date,
            "status": sub.status,
        })
        
    return response_list


@router.get("/", response_model=List[HomeworkOut])
async def get_all_homeworks(
    current_user: User = Depends(require_roles([UserRole.MUDUR, UserRole.OGRETMEN, UserRole.OGRENCI_KOCU])),
    db: AsyncSession = Depends(get_db_session),
):
    """
    Sistemdeki tüm ödevlerin listelendiği genel uç nokta.
    """
    stmt = select(Homework).where(Homework.tenant_id == current_user.tenant_id, Homework.is_deleted.is_(False))
    result = await db.execute(stmt)
    homeworks = result.scalars().all()
    
    return homeworks