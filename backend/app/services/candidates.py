"""Candidates: who asked for a place, every talk with them, and the registration that turns one into a student.

Only managers work here. Whether someone may be called about offers is asked separately, and the answer stays with the
record after the registration. A candidate who does not register has no account, so the record is erased from here.
"""
from datetime import datetime, timedelta, timezone
from secrets import token_urlsafe

from fastapi import HTTPException
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from starlette.concurrency import run_in_threadpool

from ..core.config import APP_TZ
from ..finance.services import FinanceService
from ..models import StudentParent, StudentProfile, Tenant, User, UserRole
from ..models.candidate import Candidate, CandidateEvent
from ..models.classroom import Classroom
from ..models.security_event import SecurityEvent
from ..schemas.institution import DataRecord
from ..security import hash_password
from . import enrolment
from .exam_files import fold
from .planning import full_name
from .security_events import note

ERASED = "candidate:"  # How the list of erasures next to the backups names a candidate, see erasure.reapply.
CLOSED = ("won", "lost")
STAGES = ("new", "meeting", "scholarship", "offer")
WAYS = {"allow_call": "arama", "allow_message": "SMS", "allow_email": "e-posta"}
HOW = {"form": "imzalı form", "verbal": "sözlü beyan", "web": "internet formu"}
PLANS = {"call": "Arama", "meeting": "Görüşme", "scholarship": "Burs görüşmesi"}


def add_event(db, user, candidate, kind, text):
    db.add(CandidateEvent(tenant_id=user.tenant_id, candidate_id=candidate.id, kind=kind, text=text, actor_id=user.id))


async def found(db, user, candidate_id, *, lock=True):
    query = select(Candidate).where(Candidate.id == candidate_id, Candidate.tenant_id == user.tenant_id)
    candidate = await db.scalar(query.with_for_update() if lock else query)
    if candidate is None:
        raise HTTPException(404, "Aday bulunamadı.")
    return candidate


async def open_one(db, user, candidate_id):
    candidate = await found(db, user, candidate_id)
    if candidate.state in CLOSED:
        raise HTTPException(409, "Bu adayın kaydı kapanmış. Sayfayı yenileyin.")
    return candidate


async def period(db, tenant_id):
    """Years that the record of someone who did not register is kept, or None while the institution has not decided."""
    tenant = await db.get(Tenant, tenant_id)
    return DataRecord(**tenant.preferences.get("data", {})).rules.candidates.years


def over(candidate, years):
    if years is None or candidate.state != "lost":
        return False
    day, today = candidate.closed_at.astimezone(APP_TZ).date(), datetime.now(APP_TZ).date()
    return (today.year - day.year, today.month, today.day) >= (years, day.month, day.day)


def shown(candidate, years):
    candidate.expired = over(candidate, years)
    return candidate


async def everyone(db, user):
    years = await period(db, user.tenant_id)
    return [shown(candidate, years) for candidate in await db.scalars(
        select(Candidate).where(Candidate.tenant_id == user.tenant_id).order_by(Candidate.created_at.desc(), Candidate.id))]


async def file(db, user, candidate_id):
    candidate = shown(await found(db, user, candidate_id, lock=False), await period(db, user.tenant_id))
    candidate.events = [dict(kind=event.kind, text=event.text, created_at=event.created_at, actor=full_name(first, last))
                        for event, first, last in await db.execute(
        select(CandidateEvent, User.first_name, User.last_name).join(User, CandidateEvent.actor_id == User.id).where(
            CandidateEvent.tenant_id == user.tenant_id, CandidateEvent.candidate_id == candidate.id)
        .order_by(CandidateEvent.created_at.desc(), CandidateEvent.id))]
    return candidate


async def known(db, user, data, but=None):
    """Somebody with the same name who is a student or an open candidate."""
    name = fold(full_name(data.first_name, data.last_name))
    for first, last in await db.execute(select(User.first_name, User.last_name).where(
            User.tenant_id == user.tenant_id, User.role == UserRole.OGRENCI, User.is_deleted.is_(False))):
        if fold(full_name(first, last)) == name:
            return "öğrenci"
    for found_id, first, last in await db.execute(select(Candidate.id, Candidate.first_name, Candidate.last_name).where(
            Candidate.tenant_id == user.tenant_id, Candidate.state.not_in(CLOSED))):
        if found_id != but and fold(full_name(first, last)) == name:
            return "aday"
    return None


async def add(db, user, data):
    if not data.separate and (kind := await known(db, user, data)):
        raise HTTPException(409, f"Bu adla kayıtlı bir {kind} var. Başka bir kişiyse bunu işaretleyip yeniden kaydedin.")
    candidate = Candidate(tenant_id=user.tenant_id, created_by=user.id, state="new", **data.model_dump(exclude={"separate"}))
    db.add(candidate)
    await db.flush()
    return candidate


async def change(db, user, candidate_id, data):
    candidate = await open_one(db, user, candidate_id)
    for field, value in data.model_dump().items():
        setattr(candidate, field, value)


async def step(db, user, candidate_id, data):
    """Write down what happened. Whatever was planned before is replaced by what comes next."""
    candidate = await open_one(db, user, candidate_id)
    if data.next_at and data.next_at < datetime.now(timezone.utc) - timedelta(minutes=5):
        raise HTTPException(400, "Sıradaki iş için gelecekte bir zaman seçin.")
    text = data.text
    if data.offer:
        candidate.offer_amount, candidate.offer_count, candidate.offer_until = data.offer.amount, data.offer.count, data.offer.until
        amount = f"{data.offer.amount:,.2f}".translate(str.maketrans(",.", ".,"))
        text += f" (Teklif: {amount} TL, {data.offer.count} taksit)"
    candidate.next_kind, candidate.next_at = data.next_kind, data.next_at
    if data.next_at:
        text += f" → {PLANS[data.next_kind]}: {data.next_at.astimezone(APP_TZ):%d.%m.%Y %H:%M}"
    reached = [stage for stage in (candidate.state, data.kind, data.next_kind) if stage in STAGES]
    candidate.state = max(reached, key=STAGES.index)
    add_event(db, user, candidate, data.kind, text)


async def permit(db, user, candidate_id, data):
    """What the contact person agreed to. Also possible after the registration, the record stays."""
    candidate = await found(db, user, candidate_id)
    answer = dict(allow_call=data.call, allow_message=data.message, allow_email=data.email)
    for field, value in answer.items():
        setattr(candidate, field, value)
    candidate.allowed_how, candidate.allowed_at = data.how, datetime.now(timezone.utc)
    given = ", ".join(WAYS[field] for field, value in answer.items() if value)
    add_event(db, user, candidate, "permission", f"Tanıtım iletişimi izni: {given or 'verilmedi'} ({HOW[data.how]})")


async def lose(db, user, candidate_id, reason):
    candidate = await open_one(db, user, candidate_id)
    candidate.state, candidate.closed_at = "lost", datetime.now(timezone.utc)
    candidate.next_kind = candidate.next_at = None
    add_event(db, user, candidate, "lost", reason)


async def reopen(db, user, candidate_id):
    candidate = await found(db, user, candidate_id)
    if candidate.state != "lost":
        raise HTTPException(409, "Yalnız vazgeçen aday yeniden açılabilir.")
    candidate.state, candidate.closed_at = "offer" if candidate.offer_amount else "new", None
    add_event(db, user, candidate, "reopened", "Aday yeniden açıldı.")


async def parent_of(db, user, candidate, secret):
    """The contact person as a parent account. An account that exists is used, not copied."""
    if not candidate.contact_first or not candidate.email:
        raise HTTPException(400, "Veli hesabı için velinin adını, soyadını ve e-postasını aday bilgilerine yazın.")
    email = candidate.email.lower()
    parent = await db.scalar(select(User).where(User.tenant_id == user.tenant_id, User.email == email))
    if parent is None:
        parent = User(tenant_id=user.tenant_id, email=email, first_name=candidate.contact_first, last_name=candidate.contact_last,
                      role=UserRole.VELI, phone=candidate.phone, password_hash=secret, is_active=True)
        db.add(parent)
        await db.flush()
    elif parent.role != UserRole.VELI or not parent.is_active or parent.is_deleted:
        raise HTTPException(409, "Velinin e-postası başka bir hesapta kullanılıyor.")
    return parent


async def register(db, user, candidate_id, data):
    """One transaction: the account, the class, the parent, the registration file and the contract, or none of them."""
    candidate, tenant = await open_one(db, user, candidate_id), user.tenant_id
    email = data.email.lower()
    if data.parent and not data.confirmed:
        raise HTTPException(400, "Önce velinin kimliğini ve öğrenciyle bağını kontrol ettiğinizi onaylayın.")
    if data.parent and candidate.email and candidate.email.lower() == email:
        raise HTTPException(400, "Öğrenci ve veli ayrı e-posta adresi kullanmalı.")
    if data.first_due_date and not candidate.offer_amount:
        raise HTTPException(400, "Sözleşme için önce teklif kaydedin.")
    if await db.scalar(select(User.id).where(User.tenant_id == tenant, User.email == email)):
        raise HTTPException(409, "Bu e-posta adresine sahip bir kullanıcı zaten mevcut.")
    if data.student_number and await db.scalar(select(StudentProfile.user_id).where(
            StudentProfile.tenant_id == tenant, StudentProfile.student_number == data.student_number)):
        raise HTTPException(409, "Bu öğrenci numarası başka bir öğrencide kayıtlı.")
    room = data.classroom_id and await db.scalar(select(Classroom).where(
        Classroom.tenant_id == tenant, Classroom.id == data.classroom_id, Classroom.is_deleted.is_(False)))
    if data.classroom_id and room is None:
        raise HTTPException(404, "Derslik bulunamadı.")
    # Nobody knows this password. Everyone chooses their own with a sign-in code.
    secret = await run_in_threadpool(hash_password, token_urlsafe(32))
    try:
        student = User(tenant_id=tenant, email=email, first_name=candidate.first_name, last_name=candidate.last_name,
                       role=UserRole.OGRENCI, password_hash=secret, is_active=True,
                       phone=None if candidate.contact_first else candidate.phone)
        db.add(student)
        await db.flush()
        # Without an account the contact person stays reachable as the one to call in an emergency.
        call = dict(emergency_name=full_name(candidate.contact_first, candidate.contact_last)[:120], emergency_phone=candidate.phone) \
            if candidate.contact_first and candidate.phone and not data.parent else {}
        db.add(StudentProfile(tenant_id=tenant, user_id=student.id, classroom_id=data.classroom_id,
                              class_branch=room.name[:20].strip() if room else candidate.level, student_number=data.student_number, **call))
        await enrolment.joined(db, user, student.id)
        parent = await parent_of(db, user, candidate, secret) if data.parent else None
        if parent:
            db.add(StudentParent(tenant_id=tenant, student_id=student.id, parent_id=parent.id, relation=candidate.relation, guardian=True,
                                 payer=True, verified_at=datetime.now(timezone.utc), verified_by=user.id))
            note(db, user, "parent_linked", parent.id, related=student.id, detail="guardian,payer")
        if data.first_due_date:
            await FinanceService.create_contract_with_installments(
                db, tenant, student.id, candidate.offer_amount, candidate.offer_count, data.first_due_date)
        candidate.state, candidate.student_id, candidate.closed_at = "won", student.id, datetime.now(timezone.utc)
        candidate.next_kind = candidate.next_at = None
        add_event(db, user, candidate, "won", "Kesin kayıt yapıldı.")
        await db.flush()
    except IntegrityError as exc:
        if exc.orig.sqlstate == "23505":
            raise HTTPException(409, "Kayıtlar bu sırada değişti. Sayfayı yenileyip yeniden deneyin.") from exc
        raise
    return dict(student_id=student.id, parent_id=parent.id if parent else None)


async def drop(db, tenant_id, candidate_ids):
    for table, column in ((CandidateEvent, CandidateEvent.candidate_id), (Candidate, Candidate.id)):
        await db.execute(delete(table).where(table.tenant_id == tenant_id, column.in_(candidate_ids)))


async def erase(db, user, candidates):
    """The event holds only the id. It is repeated after an older backup is restored."""
    for candidate in candidates:
        db.add(SecurityEvent(tenant_id=user.tenant_id, kind="data_erased", actor_id=user.id, detail=f"{ERASED}{candidate.id}"))
    await drop(db, user.tenant_id, [candidate.id for candidate in candidates])
    return len(candidates)


async def erase_one(db, user, candidate_id):
    candidate = await found(db, user, candidate_id)
    if candidate.state == "won":
        raise HTTPException(409, "Bu aday öğrenci oldu. Verileri öğrencinin kayıtlarıyla birlikte silinir.")
    return await erase(db, user, [candidate])


async def erase_expired(db, user):
    years = await period(db, user.tenant_id)
    lost = await db.scalars(select(Candidate).where(Candidate.tenant_id == user.tenant_id, Candidate.state == "lost").with_for_update())
    return await erase(db, user, [candidate for candidate in lost if over(candidate, years)])
