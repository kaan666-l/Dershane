"""What the manager sees about messages that left the application, and which channels are open."""
from fastapi import HTTPException
from sqlalchemy import func, select

from ..models import Tenant, User
from ..models.delivery import Delivery
from . import push_service
from .notification_service import push_open, smtp_config, system_smtp_config
from .planning import full_name

SHOWN_DAYS = 30


async def need_push(db, tenant_id):
    if not push_open(await db.get(Tenant, tenant_id)):
        raise HTTPException(409, "Kurumunuz mobil bildirim kullanmıyor.")


async def overview(db, tenant_id):
    tenant = await db.get(Tenant, tenant_id)
    recent = (Delivery.tenant_id == tenant_id,
              Delivery.created_at > func.clock_timestamp() - func.make_interval(0, 0, 0, SHOWN_DAYS))
    rows = await db.execute(select(Delivery, User).join(
        User, (User.id == Delivery.user_id) & (User.tenant_id == Delivery.tenant_id)
    ).where(*recent, Delivery.error.is_not(None)).order_by(Delivery.created_at.desc()).limit(100))
    return dict(
        mail=smtp_config(tenant) is not None, codes=system_smtp_config() is not None,
        push="closed" if not push_open(tenant) else "open" if push_service.ready() else "unready",
        sent=await db.scalar(select(func.count()).select_from(Delivery).where(*recent, Delivery.error.is_(None))),
        failed=[dict(id=row.id, person=full_name(person.first_name, person.last_name), channel=row.channel, title=row.title,
                     reason=row.error, created_at=row.created_at) for row, person in rows])
