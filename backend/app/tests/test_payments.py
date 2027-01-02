"""A payment is recorded once, a wrong one is taken back instead of changed, and the box is counted against the list."""
from datetime import datetime
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from backend.app.core.config import APP_TZ
from backend.app.main import app
from backend.app.tests.test_attendance_accounts import scope
from backend.app.tests.test_calendar_portal import portal

pytestmark = pytest.mark.asyncio
FINANCE = "/api/v1/finance"
CASH, COUNTS = FINANCE + "/cash", FINANCE + "/cash/counts"


@pytest_asyncio.fixture
async def office(portal):
    """Three instalments of 300 and a manager who records them."""
    api, login, ids, conn = portal
    made = await api.post(FINANCE + "/contracts", json=dict(
        student_id=ids[2], total_amount="900.00", installment_count=3, first_due_date="2030-01-12"))
    items = [item["id"] for item in made.json()["installments"]]

    async def enter(index):
        app.state.limiter.reset()  # These tests change person more often than anyone signs in.
        await login(index)

    async def pay(item, method="CASH", **more):
        return await api.post(f"{FINANCE}/installments/{items[item]}/manual-pay", json=dict(payment_method=method, **more))

    async def back(item, payment, reason="Yanlış öğrenci"):
        return await api.post(f"{FINANCE}/installments/{items[item]}/take-back", json=dict(payment_id=payment, reason=reason))

    async def shown(item):
        contract, = (await api.get(FINANCE + "/contracts")).json()
        return contract["installments"][item]

    async def count(counted, previous, expected=None, **more):
        return await api.post(COUNTS, json=dict(counted=counted, previous=previous, expected=expected, **more))
    return api, enter, ids, conn, pay, back, shown, count


async def test_same_request_is_carried_out_once(office):
    api, _, ids, conn, pay, back, shown, _ = office
    key = str(uuid4())
    for _ in range(3):
        sent = await pay(0, "BANK_TRANSFER", provider_ref="  D-1  ", request_id=key)
        assert sent.status_code == 200, sent.text
    assert (await pay(0, request_id=str(uuid4()))).status_code == 409
    assert (await pay(1, request_id=key)).status_code == 409
    paid = await shown(0)
    entry, = paid["payments"]
    today = datetime.now(APP_TZ).date().isoformat()
    assert (paid["status"], paid["paid_at"]) == ("PAID", today)
    assert (entry["amount"], entry["method"], entry["reference"], entry["paid_on"], entry["actor"]) == (
        "300.00", "BANK_TRANSFER", "D-1", today, "Account 1 Test")
    assert (await shown(1))["status"] == "UNPAID"

    # The answer of a request can be late. Repeating it after the correction must not collect again.
    assert (await back(0, entry["id"])).status_code == 200
    assert (await pay(0, request_id=key)).status_code == 200
    assert (await shown(0))["status"] == "UNPAID" and len((await shown(0))["payments"]) == 2


async def test_wrong_payment_is_taken_back_and_stays_visible(office):
    api, enter, ids, conn, pay, back, shown, _ = office
    await pay(0, provider_ref="12")
    first = (await shown(0))["payments"][0]["id"]
    assert (await back(0, first, reason="  ")).status_code == 422
    assert (await back(1, first)).status_code == 404
    assert (await back(0, str(uuid4()))).status_code == 404
    for index in (0, 2, 3):
        await enter(index)
        assert (await back(0, first)).status_code == 403
        for path in (CASH, COUNTS, COUNTS + "/1"):
            assert (await api.get(path)).status_code == 403
    await enter(5)
    assert (await back(0, first)).status_code == 404
    await enter(1)
    assert (await back(0, first)).status_code == 200
    assert (await back(0, first)).status_code == 409

    item = await shown(0)
    assert (item["status"], item["paid_at"]) == ("UNPAID", None)
    wrong, correction = item["payments"]
    assert (correction["amount"], correction["reverses_id"], correction["reason"], correction["method"]) == (
        "-300.00", wrong["id"], "Yanlış öğrenci", "CASH")
    assert (await back(0, correction["id"])).status_code == 404  # A correction itself cannot be taken back.
    assert (await pay(0, "PROMISSORY_NOTE")).status_code == 200
    assert [entry["amount"] for entry in (await shown(0))["payments"]] == ["300.00", "-300.00", "300.00"]

    await enter(2)
    mine = (await api.get("/api/v1/portal/my-contracts")).json()[0]["installments"][0]
    assert mine["status"] == "PAID" and "payments" not in mine
    await enter(1)
    events = (await api.get("/users/security-events", params=dict(group="data"))).json()
    assert [event["title"] for event in events].count("Tahsilat kaydı geri alındı") == 1


async def test_day_ends_with_a_counted_box(office):
    api, _, ids, conn, pay, back, shown, count = office
    await pay(0)
    assert (await api.get(CASH)).json() == dict(last=None, standing=None, entries=[])
    started = await count("50.00", 0)
    assert started.status_code == 201 and (started.json()["number"], started.json()["difference"]) == (1, "0.00")
    assert (await count("50.00", 0)).status_code == 409  # Pressed twice.

    # The payment before the first count is in the counted money already.
    day = (await api.get(CASH)).json()
    assert day["entries"] == [] and day["standing"]["expected"] == "50.00"
    await pay(1)
    await pay(2, "BANK_TRANSFER", provider_ref="D-9")
    day = (await api.get(CASH)).json()
    assert {key: day["standing"][key] for key in ("opening", "cash_in", "cash_out", "expected", "transfers", "notes")} == dict(
        opening="50.00", cash_in="300.00", cash_out="0.00", expected="350.00", transfers="300.00", notes="0.00")
    assert [(entry["student"], entry["installment_number"], entry["method"], entry["amount"]) for entry in day["entries"]] == [
        ("Account 2 Test", 2, "CASH", "300.00"), ("Account 2 Test", 3, "BANK_TRANSFER", "300.00")]

    assert (await count("340.00", 1, "50.00")).status_code == 409  # The screen was older than the last payment.
    missing = await count("340.00", 1, "350.00", explanation="  ")
    assert missing.status_code == 400 and "neden" in missing.json()["detail"]
    assert (await count("340.00", 1, "350.00", handed_over="341", explanation="Bozuk para")).status_code == 400
    assert (await count("-1", 1, "350.00", explanation="Bozuk para")).status_code == 422
    closed = await count("340.00", 1, "350.00", handed_over="300", explanation="Bozuk para eksik")
    assert closed.status_code == 201, closed.text
    assert {key: closed.json()[key] for key in ("number", "difference", "left", "explanation", "actor")} == dict(
        number=2, difference="-10.00", left="40.00", explanation="Bozuk para eksik", actor="Account 1 Test")

    # Yesterday's count stays as it was. Money given back today leaves today's box.
    await back(1, (await shown(1))["payments"][0]["id"])
    day = (await api.get(CASH)).json()
    assert (day["standing"]["opening"], day["standing"]["cash_out"], day["standing"]["expected"]) == ("40.00", "300.00", "-260.00")
    assert (await count("40.00", 2, "-260.00", explanation="Para hiç alınmamıştı")).status_code == 201
    history = (await api.get(COUNTS)).json()
    assert [(row["number"], row["cash_in"], row["cash_out"], row["difference"]) for row in history] == [
        (3, "0.00", "300.00", "300.00"), (2, "300.00", "0.00", "-10.00"), (1, "0.00", "0.00", "0.00")]
    covered = [[entry["amount"] for entry in (await api.get(f"{COUNTS}/{number}")).json()] for number in (1, 2, 3)]
    assert covered == [[], ["300.00", "300.00"], ["-300.00"]]
    assert (await api.get(COUNTS + "/4")).status_code == 404


async def test_recorded_money_cannot_be_rewritten(office):
    api, enter, ids, conn, pay, _, shown, count = office
    await count("0", 0)
    await pay(0)
    await scope(conn, (await api.get("/users/me")).json()["tenant_id"])
    for sql in ("UPDATE payments SET amount = 1", "UPDATE cash_counts SET counted = 1",
                "INSERT INTO payments (tenant_id, installment_id, amount, paid_on) SELECT tenant_id, installment_id, -1, paid_on FROM payments",
                "INSERT INTO payments (tenant_id, installment_id, amount, paid_on, reverses_id, reason) "
                "SELECT tenant_id, installment_id, -1, paid_on, id, 'a' FROM payments, generate_series(1, 2)",
                "INSERT INTO cash_counts (tenant_id, number, through, opening, cash_in, cash_out, counted, handed_over, transfers, notes, actor_id) "
                "SELECT tenant_id, 9, 0, 5, 0, 0, 4, 0, 0, 0, actor_id FROM cash_counts"):
        with pytest.raises(DBAPIError):
            async with conn.begin_nested():
                await conn.execute(text(sql))
    assert (await conn.execute(text("DELETE FROM cash_counts"))).rowcount == 0
    await enter(5)
    assert (await api.get(CASH)).json()["last"] is None and (await api.get(COUNTS)).json() == []
    assert (await api.get(COUNTS + "/1")).status_code == 404


async def test_uncounted_money_is_not_erased(office):
    """The box could never agree with a list from which the payments of one student disappeared."""
    api, enter, ids, conn, pay, _, _, count = office
    await count("0", 0)
    await enter(2)
    assert (await api.post("/data-requests/mine", json=dict(person_id=ids[2], kind="erase"))).status_code == 201
    await enter(1)
    for item in range(3):
        assert (await pay(item)).status_code == 200
    assert (await api.delete(f"/users/{ids[2]}")).status_code == 204
    plan = f"/data-requests/{(await api.get('/data-requests/')).json()[0]['id']}/plan"
    assert any("gün sonu" in reason for reason in (await api.get(plan)).json()["obstacles"])
    assert (await count("900", 1, "900.00")).status_code == 201
    assert not any("gün sonu" in reason for reason in (await api.get(plan)).json()["obstacles"])


async def test_late_evening_belongs_to_the_day_in_turkey(office, monkeypatch):
    from backend.app.finance import cash
    api, _, _, _, pay, _, shown, _ = office

    class Night(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.fromisoformat("2030-05-01T22:30:00+00:00").astimezone(tz)
    monkeypatch.setattr(cash, "datetime", Night)
    await pay(0)
    assert (await shown(0))["paid_at"] == "2030-05-02"
