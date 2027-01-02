"""Explicit consent about a student, asked and recorded apart from the privacy notice.

A text never changes once it is published, so every answer belongs to exactly the words that were read. Answers go to
the append-only history and the last one counts. Refusing closes nothing.
"""
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import and_, select

from ..core.audit import AuditLog, record
from ..models import StudentParent, StudentProfile, Tenant, User, UserRole
from .parent_rights import rights
from .planning import full_name

GIVEN, REFUSED = "CONSENT", "REFUSE"
OPEN_LIMIT = 10


def where_of(student_id):
    return f"/consents/{student_id}"


async def texts(db, tenant_id, *, lock=False):
    """The institution and its consent texts, newest first."""
    query = select(Tenant).where(Tenant.id == tenant_id)
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    tenant = await db.scalar(query)
    return tenant, tenant.preferences.get("consents", [])


async def publish(db, user, data):
    tenant, found = await texts(db, user.tenant_id, lock=True)
    if sum(not item["closed_at"] for item in found) >= OPEN_LIMIT:
        raise HTTPException(409, f"Aynı anda en çok {OPEN_LIMIT} açık rıza metni sorulabilir. Kullanmadığınızı kapatın.")
    item = dict(key=str(uuid4()), title=data.title, text=data.text, created_at=datetime.now(timezone.utc).isoformat(), closed_at=None)
    tenant.preferences = {**tenant.preferences, "consents": [item, *found]}
    await db.commit()


async def close(db, user, key):
    """The text and its answers stay as evidence, it is only asked no more."""
    tenant, found = await texts(db, user.tenant_id, lock=True)
    if not any(item["key"] == str(key) and not item["closed_at"] for item in found):
        raise HTTPException(404, "Açık rıza metni bulunamadı.")
    now = datetime.now(timezone.utc).isoformat()
    tenant.preferences = {**tenant.preferences, "consents": [
        dict(item, closed_at=now) if item["key"] == str(key) else item for item in found]}
    await db.commit()


async def last_answers(db, tenant_id, *where):
    """{(text, student, person): (given, when)}"""
    rows = await db.execute(select(AuditLog.version, AuditLog.path, AuditLog.user_id, AuditLog.action, AuditLog.created_at)
                            .distinct(AuditLog.version, AuditLog.path, AuditLog.user_id)
                            .where(AuditLog.tenant_id == tenant_id, AuditLog.action.in_((GIVEN, REFUSED)), *where)
                            .order_by(AuditLog.version, AuditLog.path, AuditLog.user_id, AuditLog.created_at.desc()))
    return {(row.version, row.path, row.user_id): (row.action == GIVEN, row.created_at) for row in rows}


async def subjects(db, user):
    """The students this person may answer for: a student for themselves, an authorised parent for each child."""
    if user.role == UserRole.OGRENCI:
        return [user]
    return list(await db.scalars(select(User).join(StudentParent, StudentParent.student_id == User.id).where(
        *rights(user.tenant_id), StudentParent.parent_id == user.id, User.tenant_id == user.tenant_id,
        User.role == UserRole.OGRENCI, User.is_deleted.is_(False)).order_by(User.first_name, User.id)))


async def mine(db, user):
    _, found = await texts(db, user.tenant_id)
    people, said = await subjects(db, user), await last_answers(db, user.tenant_id, AuditLog.user_id == user.id)
    return [dict(key=item["key"], title=item["title"], text=item["text"], students=[
        dict(student_id=person.id, name=full_name(person.first_name, person.last_name), given=given, answered_at=when)
        for person in people for given, when in [said.get((item["key"], where_of(person.id), user.id), (None, None))]])
        for item in found if not item["closed_at"] and people]


async def answer(db, user, key, student_id, given):
    await db.scalar(select(Tenant.id).where(Tenant.id == user.tenant_id).with_for_update(read=True))
    await db.scalar(select(User.id).where(User.tenant_id == user.tenant_id, User.id == user.id).with_for_update())
    entry = next((person for item in await mine(db, user) if item["key"] == str(key)
                  for person in item["students"] if person["student_id"] == student_id), None)
    if entry is None:
        raise HTTPException(404, "Açık rıza metni bulunamadı.")
    if entry["given"] is not given:
        record(db, user, GIVEN if given else REFUSED, where_of(student_id), str(key))
        await db.commit()
    return await mine(db, user)


async def overview(db, tenant_id):
    """Each text with every active student. Only the student and the parents authorised today count."""
    _, found = await texts(db, tenant_id)
    said = await last_answers(db, tenant_id)
    students = (await db.execute(select(User.id, User.first_name, User.last_name, StudentProfile.class_branch).outerjoin(
        StudentProfile, and_(StudentProfile.tenant_id == User.tenant_id, StudentProfile.user_id == User.id)).where(
        User.tenant_id == tenant_id, User.role == UserRole.OGRENCI, User.is_active.is_(True), User.is_deleted.is_(False),
    ).order_by(User.first_name, User.last_name, User.id))).all()
    parents = {}
    for student_id, parent_id, first, last, checked in await db.execute(select(
            StudentParent.student_id, User.id, User.first_name, User.last_name, StudentParent.verified_at.is_not(None)).join(
            User, and_(User.tenant_id == StudentParent.tenant_id, User.id == StudentParent.parent_id)).where(
            *rights(tenant_id), User.is_deleted.is_(False)).order_by(User.first_name, User.id)):
        parents.setdefault(student_id, []).append((parent_id, full_name(first, last), checked))

    def row(key, student):
        answers = [dict(name=name, parent=person != student.id, checked=checked, given=said[place][0], answered_at=said[place][1])
                   for person, name, checked in [*parents.get(student.id, ()), (student.id, "Öğrencinin kendisi", True)]
                   if (place := (key, where_of(student.id), person)) in said]
        # One refusal is enough. A student's own yes is shown apart, because it is not enough for a minor.
        state = ("waiting" if not answers else "refused" if not all(entry["given"] for entry in answers)
                 else "given" if any(entry["parent"] for entry in answers) else "student_only")
        return dict(student_id=student.id, name=full_name(student.first_name, student.last_name),
                    class_branch=student.class_branch, state=state, answers=answers)

    return [dict(item, students=[row(item["key"], student) for student in students]) for item in found]
