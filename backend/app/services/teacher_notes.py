"""Teacher notes: submitted by the teacher, released by the manager, read by the linked parents.

Before approval no recipient or parent notification row exists, so there is nothing a parent query could return.
"""
from collections import defaultdict
from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import and_, func, select, update
from sqlalchemy.orm import aliased

from ..models import Notification, NotificationType, StudentParent, User, UserRole
from ..models.classroom import Classroom
from ..models.etut import StudySession as Session, StudySessionStatus as State
from ..models.teacher_note import APPROVED, PENDING, REVISION, TeacherNote as Note, TeacherNoteRecipient as Recipient
from ..models.user import StudentProfile, TeacherProfile
from ..schemas.institution import Rules, preferences
from ..schemas.study import StudySessionCreate
from .notification_service import create_notification, dispatch_notification
from .planning import full_name
from .staff_scope import require_students
from .study_assignment import active_users, book, students
from .study_calendar import check_teacher, openings

REFERENCE = "TEACHER_NOTE"


def now():
    return datetime.now(timezone.utc)


async def class_of(db, tenant, student_id):
    """Active student's class label, stored with the note so that later class changes do not rewrite it."""
    row = (await db.execute(students(tenant).add_columns(Classroom.name).outerjoin(Classroom, and_(
        Classroom.id == StudentProfile.classroom_id, Classroom.tenant_id == tenant, Classroom.is_deleted.is_(False),
    )).where(User.id == student_id))).one_or_none()
    if not row:
        raise HTTPException(404, "Aktif öğrenci bulunamadı.")
    return row.class_branch or row.name


async def locked(db, tenant, note_id, *where):
    note = await db.scalar(select(Note).where(Note.tenant_id == tenant, Note.id == note_id, *where)
                           .with_for_update().execution_options(populate_existing=True))
    if not note:
        raise HTTPException(404, "Not bulunamadı.")
    return note


async def waiting(db, actor, note_id, version):
    """Lock a note for the manager. A second decision waits here and then sees the first one."""
    note = await locked(db, actor.tenant_id, note_id)
    if note.status != PENDING:
        raise HTTPException(409, "Bu not için daha önce karar verilmiş. Listeyi yenileyin.")
    if note.version != version:
        raise HTTPException(409, "Not siz ekrandayken değişti. Listeyi yenileyip güncel metni okuyun.")
    return note


async def linked_parents(db, tenant, student_ids):
    result = defaultdict(list)
    rows = await db.execute(select(StudentParent.student_id, User.id, User.first_name, User.last_name).join(
        User, User.id == StudentParent.parent_id).where(
        StudentParent.tenant_id == tenant, StudentParent.student_id.in_(student_ids),
        StudentParent.is_deleted.is_(False), *active_users(tenant, UserRole.VELI),
    ).order_by(User.first_name, User.id))
    for student, parent, *names in rows:
        result[student].append((parent, full_name(*names)))
    return result


async def listing(db, tenant, *where, oldest=False, limit=50, offset=0):
    teacher, student, manager = aliased(User), aliased(User), aliased(User)
    order = Note.submitted_at.asc() if oldest else func.coalesce(Note.decided_at, Note.submitted_at).desc()
    rows = (await db.execute(
        select(Note, teacher.first_name, teacher.last_name, TeacherProfile.branch,
               student.first_name, student.last_name, manager.first_name, manager.last_name)
        .select_from(Note).join(teacher, and_(teacher.id == Note.teacher_id, teacher.tenant_id == tenant))
        .join(student, and_(student.id == Note.student_id, student.tenant_id == tenant))
        .outerjoin(manager, and_(manager.id == Note.decided_by, manager.tenant_id == tenant))
        .outerjoin(TeacherProfile, and_(TeacherProfile.user_id == Note.teacher_id, TeacherProfile.tenant_id == tenant,
                                        TeacherProfile.is_deleted.is_(False)))
        .where(Note.tenant_id == tenant, *where).order_by(order, Note.id).limit(limit).offset(offset))).all()
    notes = [row[0] for row in rows]
    links = await linked_parents(db, tenant, {n.student_id for n in notes if n.status != APPROVED})
    delivered = defaultdict(list)
    for recipient, *names in await db.execute(
        select(Recipient, User.first_name, User.last_name)
        .join(User, and_(User.id == Recipient.parent_id, User.tenant_id == tenant))
        .where(Recipient.tenant_id == tenant, Recipient.note_id.in_([n.id for n in notes])).order_by(User.first_name, User.id)
    ):
        delivered[recipient.note_id].append(dict(
            name=full_name(*names), read_at=recipient.read_at, thanked_at=recipient.thanked_at))
    return [dict(
        id=note.id, student_id=note.student_id, student=full_name(*pupil), class_name=note.class_name,
        teacher=full_name(*author), branch=branch, tags=note.tags, body=note.body, status=note.status,
        version=note.version, reason=note.reason, submitted_at=note.submitted_at, decided_at=note.decided_at,
        decided_by=full_name(*decider) if note.decided_by else None,
        recipients=delivered[note.id] if note.status == APPROVED else [dict(name=name) for _, name in links[note.student_id]],
    ) for note, author, branch, pupil, decider in ((row[0], row[1:3], row[3], row[4:6], row[6:8]) for row in rows)]


async def one(db, tenant, note_id):
    return (await listing(db, tenant, Note.id == note_id))[0]


async def pending_count(db, tenant):
    return await db.scalar(select(func.count()).select_from(Note).where(Note.tenant_id == tenant, Note.status == PENDING))


async def submit(db, actor, data):
    await require_students(db, actor, [data.student_id])
    note = Note(tenant_id=actor.tenant_id, teacher_id=actor.id, student_id=data.student_id, tags=data.tags, body=data.body,
                class_name=await class_of(db, actor.tenant_id, data.student_id))
    db.add(note)
    await db.flush()
    result = await one(db, actor.tenant_id, note.id)
    await db.commit()
    return result


async def resubmit(db, actor, note_id, data):
    """Only a returned note can be changed by its teacher."""
    note = await locked(db, actor.tenant_id, note_id, Note.teacher_id == actor.id)
    if note.status != REVISION:
        raise HTTPException(409, "Yalnız düzeltme istenen not yeniden gönderilebilir.")
    if data.student_id != note.student_id:
        await require_students(db, actor, [data.student_id])
    note.class_name = await class_of(db, actor.tenant_id, data.student_id)
    note.student_id, note.tags, note.body = data.student_id, data.tags, data.body
    note.status, note.reason, note.decided_by, note.decided_at = PENDING, None, None, None
    note.version += 1
    note.submitted_at = now()
    await db.flush()
    result = await one(db, actor.tenant_id, note.id)
    await db.commit()
    return result


async def edit(db, actor, note_id, data):
    note = await waiting(db, actor, note_id, data.version)
    note.tags, note.body = data.tags, data.body
    note.version += 1
    await db.flush()
    result = await one(db, actor.tenant_id, note.id)
    await db.commit()
    return result


async def give_back(db, actor, note_id, data):
    note = await waiting(db, actor, note_id, data.version)
    note.status, note.reason, note.decided_by, note.decided_at = REVISION, data.reason, actor.id, now()
    await create_notification(db, actor.tenant_id, note.teacher_id, "Notunuz için düzeltme istendi",
                              "Müdürünüzün gerekçesini Veli Notları sayfasında okuyup notu düzenleyebilirsiniz.",
                              NotificationType.SYSTEM, note.id, REFERENCE)
    await db.flush()
    result = await one(db, actor.tenant_id, note.id)
    await db.commit()
    return result


async def approve(db, actor, note_id, data, background):
    """Release a note once. Recipients, inbox rows and the decision are committed together."""
    tenant = actor.tenant_id
    note = await waiting(db, actor, note_id, data.version)
    parents = (await linked_parents(db, tenant, [note.student_id]))[note.student_id]
    if not parents:
        raise HTTPException(409, "Öğrenciye bağlı aktif veli yok. Önce Kurum Ayarları sayfasından veliyi bağlayın.")
    note.status, note.decided_by, note.decided_at = APPROVED, actor.id, now()
    for parent, _ in parents:
        db.add(Recipient(tenant_id=tenant, note_id=note.id, parent_id=parent))
        # The same text goes to the phone, so it must not name the student or quote the note.
        await dispatch_notification(
            db, background, tenant, parent, "Yeni öğretmen notu",
            "Müdür onaylı yeni bir öğretmen notu var. Öğretmen Notları sayfasından okuyabilirsiniz.",
            NotificationType.SYSTEM, note.id, REFERENCE)
    await create_notification(db, tenant, note.teacher_id, "Notunuz onaylandı",
                              "Notunuz onaylandı ve bağlı velilere açıldı.", NotificationType.SYSTEM, note.id, REFERENCE)
    await db.flush()
    result = await one(db, tenant, note.id)
    await db.commit()
    return result


async def for_child(db, actor, student_id):
    tenant = actor.tenant_id
    rows = await db.execute(
        select(Note, Recipient, User.first_name, User.last_name, TeacherProfile.branch, Session.status, Session.start_datetime)
        .select_from(Note).join(Recipient, and_(Recipient.note_id == Note.id, Recipient.tenant_id == tenant, Recipient.parent_id == actor.id))
        .join(User, and_(User.id == Note.teacher_id, User.tenant_id == tenant))
        .outerjoin(TeacherProfile, and_(TeacherProfile.user_id == Note.teacher_id, TeacherProfile.tenant_id == tenant,
                                        TeacherProfile.is_deleted.is_(False)))
        .outerjoin(Session, and_(Session.id == Recipient.study_session_id, Session.tenant_id == tenant,
                                 Session.is_deleted.is_(False)))
        .where(Note.tenant_id == tenant, Note.student_id == student_id, Note.status == APPROVED)
        .order_by(Note.decided_at.desc(), Note.id).limit(100))
    return [dict(id=note.id, teacher=full_name(first, last), branch=branch, class_name=note.class_name, tags=note.tags,
                 body=note.body, approved_at=note.decided_at, read_at=recipient.read_at, thanked_at=recipient.thanked_at,
                 study_status=status, study_start=start)
            for note, recipient, first, last, branch, status, start in rows]


async def delivered_to(db, actor, note_id, *, lock=False):
    """The parent must have received the note and must still be linked to the student."""
    tenant = actor.tenant_id
    query = select(Note, Recipient).join(Recipient, and_(
        Recipient.note_id == Note.id, Recipient.tenant_id == tenant, Recipient.parent_id == actor.id,
    )).where(Note.tenant_id == tenant, Note.id == note_id, Note.status == APPROVED, select(StudentParent.id).where(
        StudentParent.tenant_id == tenant, StudentParent.parent_id == actor.id,
        StudentParent.student_id == Note.student_id, StudentParent.is_deleted.is_(False)).exists())
    if lock:
        query = query.with_for_update(of=Recipient).execution_options(populate_existing=True)
    row = (await db.execute(query)).one_or_none()
    if not row:
        raise HTTPException(404, "Not bulunamadı.")
    return row


async def set_read(db, actor, note, recipient):
    """Mark the note and this parent's own inbox row together. The caller commits."""
    recipient.read_at = recipient.read_at or now()
    await db.execute(update(Notification).where(
        Notification.tenant_id == actor.tenant_id, Notification.user_id == actor.id,
        Notification.reference_type == REFERENCE, Notification.reference_id == note.id).values(is_read=True))


async def mark_read(db, actor, note_id):
    note, recipient = await delivered_to(db, actor, note_id, lock=True)
    await set_read(db, actor, note, recipient)
    await db.commit()
    return recipient


async def thank(db, actor, note_id):
    """Thanking also reads the note. The teacher is told once, however often the button is pressed."""
    note, recipient = await delivered_to(db, actor, note_id, lock=True)
    await set_read(db, actor, note, recipient)
    if not recipient.thanked_at:
        recipient.thanked_at = now()
        await create_notification(db, actor.tenant_id, note.teacher_id, "Veliden teşekkür",
                                  f"{full_name(actor.first_name, actor.last_name)} notunuz için teşekkür etti.",
                                  NotificationType.SYSTEM, note.id, REFERENCE)
    await db.commit()
    return recipient


async def study_slots(db, actor, note_id, day):
    note, _ = await delivered_to(db, actor, note_id)
    await check_teacher(db, actor.tenant_id, note.teacher_id, allow_coach=False)
    slots, _ = await openings(db, actor.tenant_id, note.teacher_id, day, 1, student=note.student_id)
    rules = Rules(**(await preferences(db, actor.tenant_id)).get("rules", {}))
    return dict(minutes=rules.minutes, slots=slots)


async def request_study(db, actor, note_id, data):
    """Open a normal booking request for the child. A coach approves it like a student's own request."""
    tenant = actor.tenant_id
    note, recipient = await delivered_to(db, actor, note_id, lock=True)
    if recipient.study_session_id:
        state = await db.scalar(select(Session.status).where(
            Session.tenant_id == tenant, Session.id == recipient.study_session_id, Session.is_deleted.is_(False)))
        if state not in (None, State.CANCELLED):
            raise HTTPException(409, "Bu not için zaten bir etüt talebiniz var.")
    branch = await db.scalar(select(TeacherProfile.branch).where(
        TeacherProfile.tenant_id == tenant, TeacherProfile.user_id == note.teacher_id, TeacherProfile.is_deleted.is_(False)))
    named = branch and len(branch.strip()) > 1 and branch.strip() != "Genel"
    session = await book(db, tenant, note.student_id, StudySessionCreate(
        teacher_id=note.teacher_id, subject=branch.strip() if named else "Etüt", notes="Veli talebi",
        start_datetime=data.start_datetime))
    recipient.study_session_id = session.id
    result = dict(study_status=session.status, study_start=session.start_datetime)
    await db.commit()
    return result
