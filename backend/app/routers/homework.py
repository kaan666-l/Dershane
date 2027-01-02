"""
Ödev ve Performans Takibi Yönetimi (`app/routers/homework.py`)
================================================================
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, status, BackgroundTasks, Form, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import SESSION
from ..dependencies import require_roles
from ..models import User, UserRole
from ..models.user import StudentParent, StudentProfile
from .parent import linked_children, require_child
from ..services.homework_files import commit_file, download, receive_pdf
from ..services.parent_rights import rights
from ..models.homework import Homework, HomeworkSubmission, HomeworkStatus
from ..services.staff_scope import require_students, students_of
from ..services.notification_service import dispatch_notification, notify
from ..models.notification import NotificationType
from ..schemas.responses import PDF, StatusMessage, Timestamp, download as file_docs, errors

router = APIRouter(prefix="/homeworks", tags=["Homework & Performance"], responses=errors(401, 403))


# --- Pydantic Şemaları ---
class HomeworkCreate(BaseModel):
    title: str
    description: str
    due_date: datetime
    student_ids: Optional[List[uuid.UUID]] = None     # Bireysel öğrenci seçimi için
    classroom_id: Optional[uuid.UUID] = None    # Sınıfın tümüne atamak için (opsiyonel)


class HomeworkSubmissionUpdate(BaseModel):
    status: HomeworkStatus  # Öğretmen yapmayanları MISSING olarak işaretler


class FileInfo(BaseModel):
    name: str
    size: int


class HomeworkOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    teacher_id: uuid.UUID
    title: str
    description: str
    due_date: datetime
    created_at: datetime
    attachment: FileInfo | None


class StudentHomeworkStatusOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    submission_id: uuid.UUID
    homework_id: uuid.UUID
    homework_title: str
    homework_description: str
    attachment: FileInfo | None
    delivery: FileInfo | None
    submitted_at: datetime | None
    due_date: datetime
    status: HomeworkStatus


class SubmissionChecked(StatusMessage):
    new_status: HomeworkStatus


class DeliveryOut(BaseModel):
    submission_id: uuid.UUID
    status: HomeworkStatus
    submitted_at: Timestamp | None
    delivery: FileInfo | None


class StudentDeliveryOut(DeliveryOut):
    student_id: uuid.UUID
    student_name: str


TEACHING = (UserRole.OGRETMEN, UserRole.OGRENCI_KOCU)


# --- Endpoint'ler ---

@router.post("/", response_model=HomeworkOut, status_code=status.HTTP_201_CREATED, responses=errors(400, 404))
async def create_homework(
    payload: HomeworkCreate,
    current_user: User = Depends(require_roles([UserRole.MUDUR, UserRole.OGRETMEN, UserRole.OGRENCI_KOCU])),
    db: AsyncSession = SESSION,
):
    """
    Öğretmen veya Müdür tarafından yeni bir ödev oluşturur. 
    İster `student_ids` ile bireysel, ister `classroom_id` ile tüm sınıfa atanabilir.
    """
    return await _create(payload, current_user, db)


async def _create(payload, current_user, db, file=None):
    homework = await write_homework(payload, current_user, db)
    if file is not None:
        await commit_file(db, homework, file)
    else:
        await db.commit()
    return homework


async def write_homework(payload, current_user, db):
    """Ödevi ve teslim satırlarını çağıranın işleminde yazar, kaydı çağıran tamamlar."""
    students = select(User.id).where(
        User.tenant_id == current_user.tenant_id, User.role == UserRole.OGRENCI,
        User.is_deleted.is_(False), User.is_active.is_(True),
    )
    target_student_ids = set(payload.student_ids or [])
    if target_student_ids:
        await require_students(db, current_user, target_student_ids)
        valid = await db.scalars(students.where(User.id.in_(target_student_ids)))
        if set(valid) != target_student_ids:
            raise HTTPException(404, "Aktif öğrenci bulunamadı.")
    if payload.classroom_id:
        members = students.join(StudentProfile, StudentProfile.user_id == User.id).where(
            StudentProfile.tenant_id == current_user.tenant_id,
            StudentProfile.is_deleted.is_(False), StudentProfile.classroom_id == payload.classroom_id,
        )
        members = set(await db.scalars(members))
        await require_students(db, current_user, members)
        target_student_ids.update(members)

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

    await notify(db, current_user.tenant_id, "homework", target_student_ids,
                 "Yeni ödev", homework.title, NotificationType.HOMEWORK_ASSIGNED, homework.id)
    return homework


@router.patch("/submissions/{submission_id}", response_model=SubmissionChecked, status_code=status.HTTP_200_OK,
              responses=errors(404))
async def update_homework_submission_status(
    submission_id: uuid.UUID,
    payload: HomeworkSubmissionUpdate,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(require_roles([UserRole.MUDUR, UserRole.OGRETMEN, UserRole.OGRENCI_KOCU])),
    db: AsyncSession = SESSION,
):
    """
    Öğretmenin ödev kontrolünde sadece yapmayanları (MISSING) işaretlemesi için uç nokta.
    Öğrenciye ve bağlı velilerine eş zamanlı bildirim / e-posta fırlatır.
    """
    submission = await _submission(db, current_user, submission_id, edit=True)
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
            .where(*rights(current_user.tenant_id), StudentParent.student_id == submission.student_id,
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
                    user_email=parent.email,
                    student_id=submission.student_id,
                )

    await db.commit()

    return {"status": "success", "message": "Ödev durumu ve bildirim zinciri güncellendi.", "new_status": submission.status}


@router.get("/student/{student_id}", response_model=List[StudentHomeworkStatusOut], responses=errors(404))
async def get_student_homeworks(
    student_id: uuid.UUID,
    current_user: User = Depends(require_roles([UserRole.VELI, UserRole.MUDUR, UserRole.OGRETMEN,
                                                UserRole.OGRENCI_KOCU, UserRole.OGRENCI])),
    db: AsyncSession = SESSION,
):
    if current_user.role == UserRole.VELI:
        await require_child(db, current_user, student_id)
    if current_user.role == UserRole.OGRENCI and student_id != current_user.id:
        raise HTTPException(403, "Yalnızca kendi ödevlerinizi görebilirsiniz.")
    if current_user.role in TEACHING:
        await require_students(db, current_user, [student_id])

    stmt = (
        _assignments(current_user).add_columns(Homework)
        .where(HomeworkSubmission.student_id == student_id)
        .order_by(Homework.due_date.desc())
    )
    result = await db.execute(stmt)
    rows = result.all()

    response_list = []
    for sub, hw in rows:
        response_list.append({
            **_delivery(sub),
            "homework_id": hw.id,
            "homework_title": hw.title,
            "homework_description": hw.description,
            "due_date": hw.due_date,
            "attachment": hw.attachment,
        })
        
    return response_list


@router.get("/", response_model=List[HomeworkOut])
async def get_all_homeworks(
    current_user: User = Depends(require_roles([UserRole.MUDUR, UserRole.OGRETMEN, UserRole.OGRENCI_KOCU])),
    db: AsyncSession = SESSION,
):
    """
    Müdür bütün ödevleri, personel kendi verdiklerini ve kendi öğrencilerine verilenleri görür.
    """
    stmt = _visible(select(Homework).where(
        Homework.tenant_id == current_user.tenant_id, Homework.is_deleted.is_(False)), current_user)
    result = await db.execute(stmt.order_by(Homework.created_at.desc()))
    homeworks = result.scalars().all()
    
    return homeworks


staff = require_roles([UserRole.OGRETMEN, UserRole.MUDUR])
readers = require_roles([UserRole.OGRETMEN, UserRole.MUDUR, UserRole.OGRENCI, UserRole.VELI])


@router.post("/with-attachment", response_model=HomeworkOut, status_code=201,
             responses=errors(400, 404, 413, 415, 422, 429, 503))
async def create_attached_homework(
    file: UploadFile, payload: str = Form(...),
    user: User = Depends(staff), db: AsyncSession = SESSION,
):
    try:
        homework = HomeworkCreate.model_validate_json(payload)
    except ValidationError:
        raise HTTPException(422, "Ödev bilgilerini ve teslim tarihini kontrol edin.") from None
    return await _create(homework, user, db, await receive_pdf(db, user, file))


def _visible(stmt, user):
    """Kendi verdiği ödev öğrenci sınıf değiştirse de öğretmende kalır."""
    if user.role not in TEACHING:
        return stmt
    given = select(HomeworkSubmission.homework_id).where(
        HomeworkSubmission.tenant_id == user.tenant_id, HomeworkSubmission.is_deleted.is_(False),
        HomeworkSubmission.student_id.in_(students_of(user)))
    return stmt.where(or_(Homework.teacher_id == user.id, Homework.id.in_(given)))


def _assignments(user):
    stmt = select(HomeworkSubmission).join(Homework, Homework.id == HomeworkSubmission.homework_id).where(
        Homework.tenant_id == user.tenant_id, Homework.is_deleted.is_(False),
        HomeworkSubmission.tenant_id == user.tenant_id, HomeworkSubmission.is_deleted.is_(False),
    )
    if user.role in TEACHING:
        stmt = stmt.where(or_(Homework.teacher_id == user.id, HomeworkSubmission.student_id.in_(students_of(user))))
    return stmt


async def _homework(db, user, homework_id, *, edit=False):
    stmt = select(Homework).where(Homework.id == homework_id, Homework.tenant_id == user.tenant_id,
                                  Homework.is_deleted.is_(False))
    if edit:
        if user.role == UserRole.OGRETMEN:
            stmt = stmt.where(Homework.teacher_id == user.id)
        stmt = stmt.with_for_update()
    elif user.role in (UserRole.OGRENCI, UserRole.VELI):
        students = (linked_children(user).with_only_columns(User.id) if user.role == UserRole.VELI
                    else [user.id])
        stmt = stmt.where(select(HomeworkSubmission.id).where(
            HomeworkSubmission.tenant_id == user.tenant_id, HomeworkSubmission.is_deleted.is_(False),
            HomeworkSubmission.homework_id == Homework.id, HomeworkSubmission.student_id.in_(students),
        ).exists())
    homework = await db.scalar(_visible(stmt, user))
    if not homework:
        raise HTTPException(404, "Ödev bulunamadı.")
    return homework


@router.get("/{homework_id}/attachment", response_class=FileResponse, responses=file_docs(PDF) | errors(404, 422, 503))
async def get_attachment(homework_id: uuid.UUID, user: User = Depends(readers),
                         db: AsyncSession = SESSION):
    return await download(db, await _homework(db, user, homework_id))


@router.put("/{homework_id}/attachment", response_model=HomeworkOut, responses=errors(400, 404, 413, 415, 422, 429, 503))
async def replace_attachment(homework_id: uuid.UUID, file: UploadFile, user: User = Depends(staff),
                             db: AsyncSession = SESSION):
    await _homework(db, user, homework_id)
    pdf = await receive_pdf(db, user, file)
    homework = await _homework(db, user, homework_id, edit=True)
    await commit_file(db, homework, pdf)
    return homework


@router.delete("/{homework_id}/attachment", response_model=HomeworkOut, responses=errors(404))
async def remove_attachment(homework_id: uuid.UUID, user: User = Depends(staff),
                            db: AsyncSession = SESSION):
    homework = await _homework(db, user, homework_id, edit=True)
    await commit_file(db, homework, None)
    return homework


def _delivery(row):
    return dict(submission_id=row.id, status=row.status, submitted_at=row.submitted_at, delivery=row.attachment)


@router.get("/{homework_id}/submissions", response_model=List[StudentDeliveryOut], responses=errors(404))
async def list_submissions(homework_id: uuid.UUID, user: User = Depends(staff),
                           db: AsyncSession = SESSION):
    await _homework(db, user, homework_id)
    stmt = (_assignments(user).add_columns(User.first_name, User.last_name)
            .join(User, User.id == HomeworkSubmission.student_id)
            .where(HomeworkSubmission.homework_id == homework_id, User.tenant_id == user.tenant_id,
                   User.is_deleted.is_(False), User.role == UserRole.OGRENCI)
            .order_by(User.last_name, User.first_name))
    return [dict(**_delivery(row), student_id=row.student_id, student_name=f"{first} {last}")
            for row, first, last in await db.execute(stmt)]


async def _submission(db, user, submission_id, *, edit=False):
    stmt = _assignments(user).where(HomeworkSubmission.id == submission_id)
    if user.role == UserRole.OGRENCI:
        stmt = stmt.where(HomeworkSubmission.student_id == user.id)
    if edit:
        stmt = stmt.with_for_update(of=HomeworkSubmission)
    submission = await db.scalar(stmt)
    if not submission:
        raise HTTPException(404, "Teslim bulunamadı.")
    if user.role == UserRole.VELI:
        await require_child(db, user, submission.student_id)
    return submission


@router.get("/submissions/{submission_id}/file", response_class=FileResponse, responses=file_docs(PDF) | errors(404, 422, 503))
async def get_delivery(submission_id: uuid.UUID, user: User = Depends(readers),
                       db: AsyncSession = SESSION):
    return await download(db, await _submission(db, user, submission_id))


@router.put("/submissions/{submission_id}/file", response_model=DeliveryOut, responses=errors(400, 404, 413, 415, 422, 429, 503))
async def submit_pdf(submission_id: uuid.UUID, file: UploadFile,
                     user: User = Depends(require_roles([UserRole.OGRENCI])),
                     db: AsyncSession = SESSION):
    await _submission(db, user, submission_id)
    pdf = await receive_pdf(db, user, file)
    submission = await _submission(db, user, submission_id, edit=True)
    submission.status = HomeworkStatus.PENDING
    submission.submitted_at = datetime.now(timezone.utc)
    teacher = await db.scalar(select(Homework.teacher_id).where(
        Homework.tenant_id == user.tenant_id, Homework.id == submission.homework_id, Homework.is_deleted.is_(False)))
    if teacher:
        await notify(db, user.tenant_id, "submission", [teacher], "Ödev teslim edildi",
                     f"{user.first_name} {user.last_name} ödevini yükledi.",
                     NotificationType.HOMEWORK_COMPLETED, submission.homework_id)
    await commit_file(db, submission, pdf)
    return _delivery(submission)
