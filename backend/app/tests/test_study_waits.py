"""The line for a taken study hour: who is asked, how long the hour is kept, and who gets it in the end."""
import asyncio
from datetime import timedelta
from time import monotonic
from types import SimpleNamespace
from uuid import UUID

import pytest

from backend.app.routers import study_sessions
from backend.app.services import finance_reminders, study_assignment, study_calendar, study_waits
from backend.app.tests.test_calendar_portal import interval, portal
from backend.app.tests.test_lesson_attendance import LATER, clock, read, school, study, told

pytestmark = pytest.mark.asyncio
WAITING, HOURS, LINES = ("/study-sessions/waiting" + end for end in ("", "/hours", "/lines"))
FREE, GONE = "Beklediğiniz saat boşaldı", "Ayrılan süre doldu"
START = f"{LATER}T14:00:00+03:00"


@pytest.fixture
def now(clock, monkeypatch):
    for module in (study_sessions, study_assignment, study_calendar, study_waits):
        monkeypatch.setattr(module, "datetime", clock)
    return clock


async def join(api, teacher, start=START, code=204):
    answer = await api.post(WAITING, json=dict(teacher_id=teacher, subject="Optik", start_datetime=start))
    assert answer.status_code == code, answer.text
    return answer.json()["detail"] if code >= 400 else None


async def mine(api):
    return [(row["place"], row["offered_until"]) for row in (await api.get(WAITING)).json()]


async def accept(api, key, code=201):
    answer = await api.post(f"{WAITING}/{key}/accept")
    assert answer.status_code == code, answer.text
    return answer.json() if code == 201 else answer.json()["detail"]


async def key_of(api):
    return (await api.get(WAITING)).json()[0]["id"]


async def book(api, teacher, code=201, start="14:00", end="15:00"):
    answer = await api.post("/study-sessions/book", json=dict(teacher_id=teacher, subject="Optik", **interval(LATER, start, end)))
    assert answer.status_code == code, answer.text
    return answer.json() if code == 201 else answer.json()["detail"]


async def cancel(api, session):
    answer = await api.delete(f"/study-sessions/{session}/cancel")
    assert answer.status_code == 200, answer.text


async def sweep(tenant):
    """One round of what the server does by itself every minute, in an institution whose inbox was opened just now."""
    rounds = iter((None, asyncio.CancelledError()))

    async def tick(_):
        if stop := next(rounds):
            raise stop

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(finance_reminders, "last_scan", {UUID(str(tenant)): monotonic()})
        patch.setattr(finance_reminders, "asyncio", SimpleNamespace(sleep=tick))
        with pytest.raises(asyncio.CancelledError):
            await finance_reminders.run_periodically()


async def open_hours(api, teacher):
    return [(row["start"], row["end"]) for row in (await api.get("/availability/openings", params=dict(teacher_id=teacher, day=LATER))).json()]


async def test_a_free_hour_goes_down_the_line(school, now):
    api, login, ids, conn, tenant, room, lesson = school
    taken = await study(api, ids[0], ids[2], LATER)
    await login(2)
    assert (await api.get(HOURS, params=dict(teacher_id=ids[0], day=LATER))).json() == []
    assert await join(api, ids[0], code=409) == "Bu saat zaten sizin."
    for index in (6, 7):
        await login(index)
        row, = (await api.get(HOURS, params=dict(teacher_id=ids[0], day=LATER))).json()
        assert row == dict(start_datetime="2024-06-10T11:00:00+00:00", end_datetime="2024-06-10T12:00:00+00:00", waiting=index - 6, mine=False)
        assert "dolu değil" in await join(api, ids[0], f"{LATER}T15:00:00+03:00", 409)
        await join(api, ids[0])
        assert "zaten sıradasınız" in await join(api, ids[0], code=409)
        assert await mine(api) == [(index - 5, None)]
    assert "ayrılmış değil" in await accept(api, await key_of(api), 409)
    second = await key_of(api)

    # Only the manager reads who waits.
    await login(1)
    line, = (await api.get(LINES)).json()
    assert [row["student"] for row in line["students"]] == ["Account 6 Test", "Account 7 Test"] and line["teacher"] == "Account 0 Test"
    for index in (0, 2, 3, 4):
        await login(index)
        assert (await api.get(LINES)).status_code == 403
        assert index == 2 or (await api.get(WAITING)).status_code == (await api.get(HOURS, params=dict(teacher_id=ids[0], day=LATER))).status_code == 403
    await login(5)
    assert (await api.get(LINES)).json() == []

    # The hour is kept for the first one. Nobody else can take it, whoever asks.
    await login(2)
    await cancel(api, taken)
    await login(6)
    assert await mine(api) == [(1, "2024-06-05T21:00:00+00:00")]  # Twelve hours from noon.
    assert any(a <= "14:00" and b >= "15:00" for a, b in await open_hours(api, ids[0]))
    await login(7)
    assert not any(a < "15:00" and b > "14:00" for a, b in await open_hours(api, ids[0]))
    assert "ayrıldı" in await book(api, ids[0], 409) and "ayrıldı" in await book(api, ids[0], 409, "14:30", "15:30")
    assert "ayrılmış değil" in await accept(api, second, 409)
    await login(1)
    refused = await api.post("/study-sessions/assign", json=dict(teacher_id=ids[0], student_id=ids[7], subject="Kimya", **interval(LATER, "14:00", "15:00")))
    assert refused.status_code == 409 and "ayrıldı" in refused.json()["detail"]

    # Turned down, it goes to the next one at once. The time for the answer starts again.
    await login(6)
    first = await key_of(api)
    for wrong in (second, ids[0]):
        assert (await api.delete(f"{WAITING}/{wrong}")).status_code == 404
        await accept(api, wrong, 404)
    now.moment += timedelta(hours=2)
    assert (await api.delete(f"{WAITING}/{first}")).status_code == 204
    assert await mine(api) == []
    await accept(api, first, 404)
    await login(7)
    assert await mine(api) == [(1, "2024-06-05T23:00:00+00:00")]
    made = await accept(api, second)
    assert (made["status"], made["student_id"], made["subject"]) == ("PENDING", ids[7], "Optik")
    await accept(api, second, 404)
    assert await mine(api) == [] and await read(conn, tenant, "SELECT outcome FROM study_waits ORDER BY position") == [("left",), ("taken",)]
    assert [title for title, _ in await told(api, login, 6)].count(FREE) == [title for title, _ in await told(api, login, 7)].count(FREE) == 1


async def test_an_offer_ends_and_the_next_one_is_asked(school, now):
    api, login, ids, conn, tenant, room, lesson = school
    taken = await study(api, ids[0], ids[2], LATER)
    for index in (6, 7):
        await login(index)
        await join(api, ids[0])
    await login(1)
    assert (await api.patch("/tenants/me/settings", json=dict(rules=dict(offer=1)))).status_code == 200
    await cancel(api, taken)
    await login(6)
    late, until = (await api.get(WAITING)).json()[0]["id"], "2024-06-05T10:00:00+00:00"
    assert await mine(api) == [(1, until)]
    now.moment += timedelta(minutes=61)
    assert await mine(api) == [(1, None)] and "ayrılmış değil" in await accept(api, late, 409)
    await sweep(tenant)
    await sweep(tenant)
    assert await mine(api) == []
    (title, message), = [row for row in await told(api, login, 6) if row[0] == GONE]
    assert message.startswith("Optik · 10.06.2024 14:00")
    await login(7)
    assert await mine(api) == [(1, "2024-06-05T11:01:00+00:00")]
    now.moment += timedelta(hours=2)
    await sweep(tenant)

    # Nobody is left in the line, so the hour is open to everyone. Close to the lesson it is not kept for anyone.
    await login(6)
    session = await book(api, ids[0])
    await login(7)
    await join(api, ids[0])
    now.moment = now.moment.replace(day=10, hour=12, minute=50)
    await login(1)
    await cancel(api, session["id"])
    await login(7)
    assert await mine(api) == [(1, None)]
    await login(2)
    await book(api, ids[0])
    now.moment = now.moment.replace(hour=14, minute=1)
    await sweep(tenant)
    assert await read(conn, tenant, "SELECT outcome FROM study_waits ORDER BY position") == [("missed",), ("missed",), ("passed",)]


async def test_who_cannot_come_is_passed_over(school, now):
    api, login, ids, conn, tenant, room, lesson = school
    taken = await study(api, ids[0], ids[2], LATER)
    for index in (6, 7):
        await login(index)
        await join(api, ids[0])
    await login(1)
    elsewhere = await study(api, ids[4], ids[6], LATER)
    leave = await api.post("/holidays/teacher-leaves", json=dict(teacher_id=ids[0], **interval(LATER, "08:00", "18:00")))
    await cancel(api, taken)
    assert await read(conn, tenant, "SELECT offered_until FROM study_waits WHERE offered_until IS NOT NULL") == []  # The teacher is away.
    row, = (await api.get("/holidays/")).json()["leaves"]
    assert leave.status_code == 201 and (await api.delete(f"/holidays/teacher-leaves/{row['id']}")).status_code == 204
    await sweep(tenant)
    line, = (await api.get(LINES)).json()
    assert [(row["student"], bool(row["offered_until"])) for row in line["students"]] == [("Account 6 Test", False), ("Account 7 Test", True)]

    # A moved session leaves an hour too. Whoever gets it another way does not wait any longer.
    await login(7)
    await accept(api, await key_of(api))
    await login(1)
    await cancel(api, elsewhere)
    session, = [row for row in (await api.get("/study-sessions/calendar", params=dict(start=LATER, days=1))).json()["items"] if row["subject"] == "Optik"]
    moved = await api.patch(f"/study-sessions/{session['id']}/move", json=dict(expected_start=START, start_datetime=f"{LATER}T16:00:00+03:00"))
    assert moved.status_code == 200, moved.text
    assert [bool(row["offered_until"]) for row in (await api.get(LINES)).json()[0]["students"]] == [True]
    await study(api, ids[0], ids[6], LATER)
    assert (await api.get(LINES)).json() == []
    assert await read(conn, tenant, "SELECT outcome FROM study_waits") == [("taken",), ("taken",)]


async def test_a_student_waits_only_where_it_makes_sense(school, now):
    api, login, ids, conn, tenant, room, lesson = school
    hours = ("11:00", "12:00", "13:00", "14:00", "15:00", "16:00")
    for start in hours:
        await study(api, ids[0], ids[2], LATER, start, f"{int(start[:2]) + 1}:00")
    await study(api, ids[4], ids[6], LATER, "11:00", "12:00")
    await login(6)
    assert "başka bir etütte" in await join(api, ids[0], f"{LATER}T11:00:00+03:00", 400)
    await join(api, ids[2], code=404)
    await join(api, ids[5], code=404)
    await join(api, ids[0], "2024-06-03T14:00:00+03:00", 409)
    for start in hours[1:]:
        await join(api, ids[0], f"{LATER}T{start}:00+03:00")
    await login(7)
    for start in hours[:5]:
        await join(api, ids[0], f"{LATER}T{start}:00+03:00")
    assert "En fazla 5 saat" in await join(api, ids[0], f"{LATER}T16:00:00+03:00", 409)
    assert [row["place"] for row in (await api.get(WAITING)).json()] == [1, 2, 2, 2, 2]
