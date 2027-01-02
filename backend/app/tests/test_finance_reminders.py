"""Each person gets one in-app reminder per installment and stage."""
from datetime import date, datetime
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text

from backend.app import database
from backend.app.core.config import APP_TZ
from backend.app.main import app
from backend.app.services import finance_reminders
from backend.app.tests.test_attendance_accounts import scope
from backend.app.tests.test_calendar_portal import portal

pytestmark = pytest.mark.asyncio


async def add_installment(conn, tenant, student, due, status="UNPAID", deleted=False):
    """Insert a contract with one installment and return the installment id."""
    keys = dict(c=uuid4(), i=uuid4(), t=tenant, s=student, due=due, status=status, deleted=deleted)
    await scope(conn, tenant)
    await conn.execute(text("""INSERT INTO contracts (id, tenant_id, student_id, total_amount, installment_count)
        VALUES (:c, :t, :s, 100, 1)"""), keys)
    await conn.execute(text(f"""INSERT INTO installments
        (id, tenant_id, contract_id, installment_number, amount, due_date, status, is_deleted)
        VALUES (:i, :t, :c, 1, 100, :due, '{status}', :deleted)"""), keys)
    await scope(conn, None)
    return keys["i"]


async def scan(tenant, day):
    async with database.AsyncSessionLocal() as db:
        await database.bind_tenant(db, UUID(tenant))
        count = await finance_reminders.scan(db, UUID(tenant), day)
        await db.commit()
        return count


async def test_every_stage_is_sent_once(portal):
    api, login, ids, conn = portal
    tenant = (await api.get("/users/me")).json()["tenant_id"]
    due = date(2030, 1, 10)
    item = await add_installment(conn, tenant, ids[2], due)
    await add_installment(conn, tenant, ids[2], due, status="PAID")
    await add_installment(conn, tenant, ids[2], due, deleted=True)
    # Varsayılan hatırlatma üç gün öncedir. Alıcılar müdür ve bağlı velidir.
    for day, count in ((6, 0), (7, 2), (7, 0), (9, 0), (10, 2), (10, 0), (11, 2), (12, 0)):
        assert await scan(tenant, date(2030, 1, day)) == count, day
    await scope(conn, tenant)
    rows = (await conn.execute(text(
        "SELECT user_id, title, message FROM notifications WHERE type='REMINDER' AND reference_id=:i"), {"i": item})).all()
    assert len(rows) == 6 and {str(row.user_id) for row in rows} == {ids[1], ids[3]}
    assert {row.title for row in rows} == set(finance_reminders.TITLES.values())
    assert all("Account 2 Test" in row.message and "10.01.2030" in row.message for row in rows)
    actions = {ids[1]: "Ödenmemiş taksiti Finans bölümünden kontrol edin.",
               ids[3]: "Finans bölümünden kontrol edip ödemeyi unutmayın."}
    assert all(row.message.endswith(actions[str(row.user_id)]) for row in rows)
    await scope(conn, None)
    await login(5)
    away = (await api.get("/users/me")).json()["tenant_id"]
    assert await scan(away, due) == 0
    assert (await api.get("/notifications/")).json() == []


async def test_paid_installment_is_silent_and_setting_is_used(portal):
    api, _, ids, conn = portal
    tenant = (await api.get("/users/me")).json()["tenant_id"]
    due = date(2030, 1, 10)
    item = await add_installment(conn, tenant, ids[7], due)
    await scope(conn, tenant)
    await conn.execute(text("""UPDATE tenants SET preferences = preferences || '{"finance": {"reminder_days": 10}}'::jsonb
        WHERE id=:t"""), {"t": tenant})
    await scope(conn, None)
    # Bağlı velisi olmayan öğrencide yalnız müdür bildirim alır.
    assert await scan(tenant, date(2029, 12, 31)) == 1
    paid = await api.post(f"/api/v1/finance/installments/{item}/manual-pay", json={"payment_method": "CASH"})
    assert paid.status_code == 200
    assert await scan(tenant, due) == 0 and await scan(tenant, date(2030, 2, 1)) == 0


async def test_inbox_request_starts_the_scan(portal):
    api, login, ids, conn = portal
    tenant = (await api.get("/users/me")).json()["tenant_id"]
    await add_installment(conn, tenant, ids[2], datetime.now(APP_TZ).date())
    app.state.limiter.reset()
    for index, count in ((0, 0), (3, 1), (3, 1), (1, 1), (2, 0)):
        await login(index)
        inbox = (await api.get("/notifications/")).json()
        assert [row["type"] for row in inbox] == ["REMINDER"] * count
    assert UUID(tenant) in finance_reminders.last_scan
