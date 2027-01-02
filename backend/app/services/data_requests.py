"""Requests of people about their own data, from the application to the answer. What erasing means is in erasure.py."""
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import aliased

from ..core.config import APP_TZ
from ..models import NotificationType, StudentParent, User, UserRole
from ..models.data_request import DataRequest
from ..schemas.data_request import DAYS
from . import data_copy, erasure
from .notification_service import create_notification
from .parent_rights import rights
from .planning import full_name
from .security_events import note

KINDS = {"access": "bilgi ve veri kopyası", "correct": "düzeltme", "erase": "silme", "object": "itiraz"}


def view(row):
    return dict(id=row.id, kind=row.kind, detail=row.detail, received_on=row.received_on, due_on=row.received_on + timedelta(days=DAYS),
                state=row.state, answer=row.answer, closed_at=row.closed_at)


async def people_of(db, user):
    """Whose data this account may ask about: its own, and that of the children whose authorised parent it is."""
    people = [dict(id=user.id, name=full_name(user.first_name, user.last_name))]
    if user.role == UserRole.VELI:
        children = await db.scalars(select(User).join(StudentParent, StudentParent.student_id == User.id).where(
            *rights(user.tenant_id), StudentParent.parent_id == user.id, User.tenant_id == user.tenant_id,
            User.is_deleted.is_(False), User.erased_at.is_(None)).order_by(User.first_name, User.id))
        people += [dict(id=child.id, name=full_name(child.first_name, child.last_name)) for child in children]
    return people


async def mine(db, user):
    people = await people_of(db, user)
    names = {person["id"]: person["name"] for person in people}
    rows = await db.scalars(select(DataRequest).where(
        DataRequest.tenant_id == user.tenant_id, DataRequest.requester_id == user.id, DataRequest.person_id.in_(names),
    ).order_by(DataRequest.created_at.desc()))
    return dict(people=people, items=[dict(view(row), person=names[row.person_id]) for row in rows])


async def add(db, row):
    db.add(row)
    try:
        await db.flush()
    except IntegrityError as exc:
        if "uq_data_request_open" not in str(exc.orig):
            raise
        raise HTTPException(409, "Bu kişi için aynı konuda yanıt bekleyen bir başvuru var.") from None


async def apply(db, user, data):
    names = {person["id"]: person["name"] for person in await people_of(db, user)}
    if data.person_id not in names:
        raise HTTPException(404, "Bu kişi adına başvuramazsınız.")
    now = datetime.now(timezone.utc)
    row = DataRequest(tenant_id=user.tenant_id, person_id=data.person_id, requester_id=user.id, kind=data.kind, detail=data.detail or None,
                      received_on=now.astimezone(APP_TZ).date(), verified_at=now, verified_how="account")
    await add(db, row)
    managers = await db.scalars(select(User.id).where(
        User.tenant_id == user.tenant_id, User.role == UserRole.MUDUR, User.is_active.is_(True), User.is_deleted.is_(False)))
    for manager in managers:
        await create_notification(
            db, user.tenant_id, manager, "Yeni kişisel veri başvurusu",
            f"Konu: {KINDS[data.kind]}. En geç {row.received_on + timedelta(days=DAYS):%d.%m.%Y} günü yanıtlayın. "
            "Kurum Ayarları > Gizlilik bölümünde.", NotificationType.SYSTEM)
    await db.commit()


async def enter(db, manager, data):
    """A request on paper or by e-mail. The period counts from the day it arrived."""
    await erasure.person_of(db, manager.tenant_id, data.person_id)
    await add(db, DataRequest(tenant_id=manager.tenant_id, person_id=data.person_id, requester_name=data.requester_name or None,
                              kind=data.kind, detail=data.detail or None, received_on=data.received_on))
    await db.commit()


async def overview(db, tenant_id):
    person, requester, checker, closer = (aliased(User) for _ in range(4))
    query = select(DataRequest, person, requester, checker, closer).join(
        person, (person.tenant_id == DataRequest.tenant_id) & (person.id == DataRequest.person_id))
    for column, other in ((DataRequest.requester_id, requester), (DataRequest.verified_by, checker), (DataRequest.closed_by, closer)):
        query = query.outerjoin(other, (other.tenant_id == DataRequest.tenant_id) & (other.id == column))
    rows = await db.execute(query.where(DataRequest.tenant_id == tenant_id).order_by(
        DataRequest.state != "open", DataRequest.received_on, DataRequest.created_at))

    def name(user):
        return user and full_name(user.first_name, user.last_name)

    return [dict(view(row), person=name(subject), person_id=subject.id, role=subject.role.value,
                 requester=row.requester_name or (name(asked) if asked and asked.id != subject.id else None),
                 from_account=row.requester_id is not None, verified_at=row.verified_at, verified_by=name(checked),
                 verified_how=row.verified_how, closed_by=name(closed)) for row, subject, asked, checked, closed in rows]


async def open_request(db, manager, key, *, verified=True):
    row = await db.scalar(select(DataRequest).where(DataRequest.id == key, DataRequest.tenant_id == manager.tenant_id).with_for_update())
    if row is None:
        raise HTTPException(404, "Başvuru bulunamadı.")
    if row.state != "open":
        raise HTTPException(409, "Bu başvuru daha önce sonuçlandırıldı.")
    if verified and row.verified_at is None:
        raise HTTPException(409, "Önce başvuranın kimliğini kontrol edin.")
    return row


async def verify(db, manager, key, how):
    row = await open_request(db, manager, key, verified=False)
    if row.verified_at:
        raise HTTPException(409, "Başvuranın kimliği daha önce kontrol edildi.")
    row.verified_at, row.verified_by, row.verified_how = datetime.now(timezone.utc), manager.id, how
    await db.commit()


async def plan(db, manager, key):
    row = await open_request(db, manager, key)
    if row.kind != "erase":
        raise HTTPException(409, "Bu başvuru silme talebi değil.")
    asked = await erasure.person_of(db, manager.tenant_id, row.requester_id or row.person_id)
    return dict(await erasure.plan(db, await erasure.person_of(db, manager.tenant_id, row.person_id)),
                reach=[] if row.requester_name else [value for value in (asked.email, asked.phone) if value])


async def copy(db, manager, key):
    row = await open_request(db, manager, key)
    if row.kind != "access":
        raise HTTPException(409, "Veri kopyası yalnız bilgi talebinde hazırlanır.")
    data = await data_copy.workbook(db, await erasure.person_of(db, manager.tenant_id, row.person_id))
    note(db, manager, "data_copied", row.person_id)
    await db.commit()
    return data


async def conclude(db, manager, key, data):
    row, files = await open_request(db, manager, key, verified=data.accepted), []
    answer = data.answer
    if data.accepted and row.kind == "erase":
        answer, files = await erasure.erase_on_request(db, manager, row.person_id, parents=data.parents)
    elif len(answer) < 10:
        raise HTTPException(422, "Başvurana verilecek yanıtı yazın.")
    row.state, row.answer = "answered" if data.accepted else "refused", answer
    row.closed_at, row.closed_by = datetime.now(timezone.utc), manager.id
    # An erased account is closed, so its owner gets the answer from the manager.
    if row.requester_id and await db.scalar(select(User.id).where(
            User.id == row.requester_id, User.tenant_id == manager.tenant_id, User.is_active.is_(True), User.is_deleted.is_(False))):
        await create_notification(db, manager.tenant_id, row.requester_id, "Kişisel veri başvurunuz yanıtlandı",
                                  "Yanıtı Profilim sayfasında okuyabilirsiniz.", NotificationType.SYSTEM)
    await db.commit()
    await erasure.drop_files(files)
