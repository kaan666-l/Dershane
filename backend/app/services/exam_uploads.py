"""Every saved result file is one upload. It is taken back as a whole, and other exams stay."""
from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import and_, delete, select, update
from sqlalchemy.orm import aliased

from ..guidance.models import PracticeExam, StudentRiskLog
from ..guidance.services import GuidanceService
from ..models import User, UserRole
from ..models.exam_upload import ExamUpload as Upload
from ..models.notification import Notification
from ..schemas.institution import Rules, preferences
from .names import full_name

SHOWN = 300


async def add(db, actor, form, students, file_name=None, corrects=None):
    """The record comes first, the results point at it."""
    upload = Upload(tenant_id=actor.tenant_id, title=form.title, exam_date=form.exam_date, file_name=file_name and file_name[-120:],
                    students=students, corrects=corrects, actor_id=actor.id)
    db.add(upload)
    await db.flush()
    return upload.id


async def everyone(db, actor, key=None):
    """Newest first. A manager sees the whole institution, others what they saved themselves."""
    tenant, closer = actor.tenant_id, aliased(User)
    asked = select(Upload, User.first_name, User.last_name, closer.first_name, closer.last_name).join(
        User, and_(User.tenant_id == Upload.tenant_id, User.id == Upload.actor_id)).outerjoin(
        closer, and_(closer.tenant_id == Upload.tenant_id, closer.id == Upload.withdrawn_by)).where(Upload.tenant_id == tenant)
    if actor.role != UserRole.MUDUR:
        asked = asked.where(Upload.actor_id == actor.id)
    if key:
        asked = asked.where(Upload.id == key)
    rows = (await db.execute(asked.order_by(Upload.created_at.desc(), Upload.id).limit(SHOWN))).all()
    alone = [upload.id for upload, *_ in rows if upload.file_name is None and upload.withdrawn_at is None]
    names = {} if not alone else {upload: full_name(first, last) for upload, first, last in await db.execute(
        select(PracticeExam.upload_id, User.first_name, User.last_name).join(User, and_(
            User.tenant_id == PracticeExam.tenant_id, User.id == PracticeExam.student_id)).where(
            PracticeExam.tenant_id == tenant, PracticeExam.upload_id.in_(alone)))}
    return [dict(id=upload.id, title=upload.title, exam_date=upload.exam_date, file_name=upload.file_name, students=upload.students,
                 student=names.get(upload.id), corrects=upload.corrects, actor=full_name(first, last), created_at=upload.created_at,
                 withdrawn_at=upload.withdrawn_at, withdrawn_by=full_name(*closed) if upload.withdrawn_by else None, reason=upload.reason)
            for upload, first, last, *closed in rows]


async def remove(db, actor, key, reason, others=()):
    """Take the results of one file out inside the caller's transaction. Returns the students it was about.

    `others` are students the caller writes for next. All of them are locked in one order, as saving an exam does.
    """
    tenant = actor.tenant_id
    mine = (PracticeExam.tenant_id == tenant, PracticeExam.upload_id == key)
    students = set(await db.scalars(select(PracticeExam.student_id).where(*mine)))
    await db.execute(select(User.id).where(User.tenant_id == tenant, User.id.in_(students | set(others))).order_by(User.id).with_for_update())
    upload = await db.scalar(select(Upload).where(Upload.tenant_id == tenant, Upload.id == key).with_for_update())
    if upload is None:
        raise HTTPException(404, "Yükleme bulunamadı. Listeyi yenileyin.")
    if actor.role != UserRole.MUDUR and upload.actor_id != actor.id:
        raise HTTPException(403, "Bu yüklemeyi yalnız yükleyen kişi veya müdür geri alabilir.")
    if upload.withdrawn_at:
        raise HTTPException(409, "Bu yükleme daha önce geri alındı. Listeyi yenileyin.")
    exams = select(PracticeExam.id).where(*mine)
    risks = (StudentRiskLog.tenant_id == tenant, StudentRiskLog.exam_id.in_(exams))
    await db.execute(delete(Notification).where(Notification.tenant_id == tenant, Notification.reference_type == "risk",
                                                Notification.is_read.is_(False), Notification.reference_id.in_(exams)))
    await db.execute(delete(StudentRiskLog).where(*risks, StudentRiskLog.is_resolved.is_(False)))
    # What somebody already did about a warning stays, without the result.
    await db.execute(update(StudentRiskLog).where(*risks).values(exam_id=None))
    await db.execute(delete(PracticeExam).where(*mine))
    upload.withdrawn_at, upload.withdrawn_by, upload.reason = datetime.now(timezone.utc), actor.id, reason
    await db.flush()
    return students


async def take_back(db, actor, key, reason):
    students = await remove(db, actor, key, reason)
    await GuidanceService.analyze_students(db, actor.tenant_id, students, Rules(**(await preferences(db, actor.tenant_id)).get("rules", {})))
    answer, = await everyone(db, actor, key)
    await db.commit()
    return answer
