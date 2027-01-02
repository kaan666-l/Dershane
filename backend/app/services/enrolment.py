"""What has to be done when a student joins and when a student leaves, and who did it.

The institution writes both lists in its settings. A file copies the list of that day, so an old file keeps saying what
was asked then. Registration opens one file, departure opens the other, and the manager can open either by hand.
"""
from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import and_, select
from sqlalchemy.exc import IntegrityError

from ..core.config import APP_TZ
from ..models import StudentProfile, Tenant, User, UserRole
from ..models.enrolment import EnrolmentFile
from ..schemas.institution import Enrolment
from .planning import full_name

NAMES = {"join": "kayıt", "leave": "ayrılma"}
WAITING = "waiting"


async def steps_for(db, tenant_id, kind):
    tenant = await db.get(Tenant, tenant_id)
    rules = Enrolment(**tenant.preferences.get("enrolment", {}))
    return [dict(step.model_dump(), state=WAITING, at=None, by=None) for step in getattr(rules, kind)]


async def newest(db, student):
    return await db.scalar(select(EnrolmentFile).where(
        EnrolmentFile.tenant_id == student.tenant_id, EnrolmentFile.student_id == student.id,
    ).order_by(EnrolmentFile.created_at.desc()).limit(1))


def add(db, actor, student_id, kind, steps, day=None):
    db.add(EnrolmentFile(tenant_id=actor.tenant_id, student_id=student_id, kind=kind, steps=steps, created_by=actor.id,
                         on_date=day or datetime.now(APP_TZ).date()))


async def joined(db, actor, *student_ids):
    """New accounts. Nothing happens while the institution has no list."""
    if steps := await steps_for(db, actor.tenant_id, "join"):
        for student_id in student_ids:
            add(db, actor, student_id, "join", steps)


async def left(db, actor, student):
    last = await newest(db, student)
    if not (last and last.kind == "leave") and (steps := await steps_for(db, actor.tenant_id, "leave")):
        add(db, actor, student.id, "leave", steps)


async def returned(db, actor, student):
    """An untouched departure was a mistake. After a real one the student registers again."""
    last = await newest(db, student)
    if last is None or last.kind != "leave":
        return
    if all(step["state"] == WAITING for step in last.steps):
        await db.delete(last)
    else:
        await joined(db, actor, student.id)


async def student_of(db, actor, student_id, *, lock=False):
    query = select(User).where(User.id == student_id, User.tenant_id == actor.tenant_id, User.role == UserRole.OGRENCI,
                               User.is_deleted.is_(False))
    student = await db.scalar(query.with_for_update() if lock else query)
    if student is None:
        raise HTTPException(404, "Öğrenci bulunamadı.")
    return student


async def file_of(db, actor, file_id):
    file = await db.scalar(select(EnrolmentFile).join(User, and_(
        User.tenant_id == EnrolmentFile.tenant_id, User.id == EnrolmentFile.student_id)).where(
        EnrolmentFile.id == file_id, EnrolmentFile.tenant_id == actor.tenant_id, User.is_deleted.is_(False),
    ).with_for_update(of=EnrolmentFile))
    if file is None:
        raise HTTPException(404, "Dosya bulunamadı. Listeyi yenileyin.")
    return file


async def files(db, actor, student_id):
    await student_of(db, actor, student_id)
    found = list(await db.scalars(select(EnrolmentFile).where(
        EnrolmentFile.tenant_id == actor.tenant_id, EnrolmentFile.student_id == student_id,
    ).order_by(EnrolmentFile.created_at.desc())))
    people = {step["by"] for file in found for step in file.steps if step["by"]}
    names = {str(person): full_name(first, last) for person, first, last in await db.execute(select(
        User.id, User.first_name, User.last_name).where(User.tenant_id == actor.tenant_id, User.id.in_(people)))}
    return [dict(id=file.id, kind=file.kind, on_date=file.on_date, finished_at=file.finished_at,
                 steps=[dict(step, by=names.get(step["by"])) for step in file.steps]) for file in found]


async def start(db, actor, student_id, kind, day):
    student = await student_of(db, actor, student_id, lock=True)
    if student.erased_at:
        raise HTTPException(409, "Bu kişinin verileri silindi. Yeni dosya açılamaz.")
    if await db.scalar(select(EnrolmentFile.id).where(
            EnrolmentFile.tenant_id == actor.tenant_id, EnrolmentFile.student_id == student.id, EnrolmentFile.kind == kind,
            EnrolmentFile.finished_at.is_(None))):
        raise HTTPException(409, f"Bu öğrencinin tamamlanmamış bir {NAMES[kind]} dosyası zaten var.")
    steps = await steps_for(db, actor.tenant_id, kind)
    if not steps:
        raise HTTPException(409, f"Önce Kurum Ayarları > Kayıt ve ayrılma bölümünde {NAMES[kind]} işlemlerini yazın.")
    add(db, actor, student.id, kind, steps, day)
    await db.commit()


async def mark(db, actor, file_id, number, state):
    file = await file_of(db, actor, file_id)
    student_id, kind = file.student_id, file.kind
    if number >= len(file.steps):
        raise HTTPException(404, "İşlem bulunamadı. Listeyi yenileyin.")
    if file.steps[number]["state"] != state:
        now = datetime.now(timezone.utc)
        answer = dict(at=None, by=None) if state == WAITING else dict(at=now.isoformat(), by=str(actor.id))
        file.steps = [dict(step, state=state, **answer) if i == number else step for i, step in enumerate(file.steps)]
        waiting = any(step["state"] == WAITING for step in file.steps)
        file.finished_at = None if waiting else file.finished_at or now
        try:
            await db.commit()
        except IntegrityError as exc:
            if exc.orig.sqlstate == "23505":
                raise HTTPException(409, f"Öğrencinin yeni bir {NAMES[kind]} dosyası açık. Önce onu tamamlayın.") from exc
            raise
    return student_id


async def set_date(db, actor, file_id, day):
    file = await file_of(db, actor, file_id)
    student_id, file.on_date = file.student_id, day
    await db.commit()
    return student_id


async def remove(db, actor, file_id):
    """Only a file that was opened by mistake. Work that was done stays on record."""
    file = await file_of(db, actor, file_id)
    if any(step["state"] != WAITING for step in file.steps):
        raise HTTPException(409, "İşlem yapılmış dosya silinemez. Yanlış işaretleri geri alın veya dosyayı tamamlayın.")
    await db.delete(file)
    await db.commit()


async def waiting(db, tenant_id):
    """Every step that is still waiting, the oldest file first."""
    rows = await db.execute(select(EnrolmentFile, User.first_name, User.last_name, StudentProfile.class_branch).join(User, and_(
        User.tenant_id == EnrolmentFile.tenant_id, User.id == EnrolmentFile.student_id)).outerjoin(StudentProfile, and_(
        StudentProfile.tenant_id == EnrolmentFile.tenant_id, StudentProfile.user_id == EnrolmentFile.student_id)).where(
        EnrolmentFile.tenant_id == tenant_id, EnrolmentFile.finished_at.is_(None), User.is_deleted.is_(False),
    ).order_by(EnrolmentFile.on_date, EnrolmentFile.created_at))
    return [dict(file_id=file.id, number=number, student_id=file.student_id, student=full_name(first, last), class_branch=branch,
                 kind=file.kind, on_date=file.on_date, title=step["title"], official=step["official"])
            for file, first, last, branch in rows for number, step in enumerate(file.steps) if step["state"] == WAITING]
