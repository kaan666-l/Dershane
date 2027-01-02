"""In-app installment reminders, once per person and stage.

There is no external scheduler. An institution is scanned when one of its users reads the inbox and then every
INTERVAL seconds while this server process runs. Nothing is produced while the server is off, and after a restart
an institution waits for its first inbox request.
"""
import asyncio
import logging
from datetime import datetime, timedelta
from time import monotonic

from sqlalchemy import and_, case, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import aliased

from .. import database
from ..core.config import APP_TZ
from ..finance.models import Contract, Installment, InstallmentReminder as Reminder, InstallmentStatus
from ..models import NotificationType, StudentParent, Tenant, User, UserRole
from ..schemas.institution import Finance
from .notification_service import create_notification
from .parent_rights import rights
from .planning import full_name
from . import study_waits

logger = logging.getLogger(__name__)
INTERVAL = 15 * 60
BATCH = 500
TITLES = {"upcoming": "Taksit günü yaklaşıyor", "due": "Taksitin son günü bugün", "overdue": "Taksit gecikti"}
ACTIONS = {
    UserRole.MUDUR: "Ödenmemiş taksiti Finans bölümünden kontrol edin.",
    UserRole.VELI: "Finans bölümünden kontrol edip ödemeyi unutmayın.",
}
REFERENCE = "INSTALLMENT"

# Institutions seen by this process and the time of their last scan.
last_scan = {}


async def scan(db, tenant, today=None):
    """Create the missing reminders and return how many were written. The caller commits.

    Installments being paid at this moment are skipped. When two scans overlap, the second insert finds the
    reminder row of the first one and writes no notification.
    """
    record = await db.get(Tenant, tenant)
    if not record or not record.is_active or record.is_deleted:
        return 0
    today = today or datetime.now(APP_TZ).date()
    limit = today + timedelta(days=Finance(**record.preferences.get("finance", {})).reminder_days)
    student = aliased(User)
    stage = case((Installment.due_date < today, "overdue"), (Installment.due_date == today, "due"), else_="upcoming")
    child = select(StudentParent.id).where(
        *rights(tenant, money=True), StudentParent.parent_id == User.id, StudentParent.student_id == Contract.student_id,
    ).correlate(User, Contract).exists()
    sent = select(Reminder.stage).where(
        Reminder.tenant_id == tenant, Reminder.installment_id == Installment.id,
        Reminder.user_id == User.id, Reminder.stage == stage).correlate(Installment, User).exists()
    rows = (await db.execute(
        select(Installment.id, User.id.label("user_id"), User.role, stage.label("stage"), Installment.installment_number,
               Installment.due_date, student.id.label("student_id"), student.first_name, student.last_name)
        .select_from(Installment)
        .join(Contract, and_(Contract.id == Installment.contract_id, Contract.tenant_id == tenant,
                             Contract.is_deleted.is_(False)))
        .join(student, and_(student.id == Contract.student_id, student.tenant_id == tenant, student.is_deleted.is_(False)))
        .join(User, and_(User.tenant_id == tenant, User.is_active.is_(True), User.is_deleted.is_(False),
                         or_(User.role == UserRole.MUDUR, and_(User.role == UserRole.VELI, child))))
        .where(Installment.tenant_id == tenant, Installment.is_deleted.is_(False),
               Installment.status != InstallmentStatus.PAID, Installment.due_date <= limit, ~sent)
        .order_by(Installment.id, User.id).limit(BATCH).with_for_update(read=True, of=Installment, skip_locked=True)
    )).all()
    if not rows:
        return 0
    table = Reminder.__table__
    created = {(row.installment_id, row.user_id) for row in await db.execute(
        insert(table)
        .values([dict(tenant_id=tenant, installment_id=row.id, user_id=row.user_id, stage=row.stage) for row in rows])
        .on_conflict_do_nothing().returning(table.c.installment_id, table.c.user_id))}
    for row in rows:
        if (row.id, row.user_id) in created:
            await create_notification(
                db, tenant, row.user_id, TITLES[row.stage],
                f"{full_name(row.first_name, row.last_name)} · {row.installment_number}. taksit · "
                f"Son gün {row.due_date:%d.%m.%Y}. {ACTIONS[row.role]}", NotificationType.REMINDER, row.id, REFERENCE,
                row.student_id if row.role == UserRole.VELI else None)
    await db.flush()
    return len(created)


async def refresh(db, tenant):
    """Scan at most once per INTERVAL. The inbox stays readable when the scan fails."""
    now = monotonic()
    if tenant in last_scan and now - last_scan[tenant] < INTERVAL:
        return
    last_scan[tenant] = now
    try:
        async with db.begin_nested():
            count = await scan(db, tenant)
        await db.commit()
        if count == BATCH:
            last_scan[tenant] = now - INTERVAL  # More rows are waiting for the next request.
    except SQLAlchemyError as exc:
        # The text and stack trace may hold SQL and personal data. The class is enough to find the cause.
        logger.error("Taksit hatırlatmaları oluşturulamadı. Hata sınıfı: %s", type(exc).__name__)
        await db.rollback()


async def run_periodically():
    """Refresh the institutions this process already knows, each in its own tenant-bound session. Study hours whose offer
    ended go to the next student in the line at the same time."""
    while True:
        await asyncio.sleep(60)
        for tenant in list(last_scan):
            try:
                async with database.AsyncSessionLocal() as db:
                    await database.bind_tenant(db, tenant)
                    await refresh(db, tenant)  # Returns at once when a request did the scan. The line of a study hour does not wait for it.
                    await study_waits.sweep(db, tenant)
            except Exception as exc:
                logger.error("Düzenli tarama tamamlanamadı. Hata sınıfı: %s", type(exc).__name__)
