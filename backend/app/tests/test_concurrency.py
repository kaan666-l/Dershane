"""Two real PostgreSQL transactions compete for one right. One wins, the other gets a business refusal.

The leader runs the real route or service and is held just before COMMIT. The follower then starts, and
PostgreSQL itself reports whether it waits for the leader. No outcome depends on an assumed delay.
"""
import asyncio
import os
from datetime import date, datetime, time, timedelta
from time import time as time_now
from types import SimpleNamespace
from uuid import uuid4

import pytest
import pytest_asyncio
from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from backend.app import database
from backend.app.finance import cash, router as finance
from backend.app.finance.models import Contract, Installment
from backend.app.finance.router import manual_pay_installment
from backend.app.finance.schemas import CashClose, ManualPaymentRequest
from backend.app.guidance.router import approve_plan, save_exam
from backend.app.guidance.schemas import ExamInput
from backend.app.models import Tenant, User, UserRole
from backend.app.models.classroom import Classroom
from backend.app.models.etut import ClassSchedule
from backend.app.models.staff_scope import StaffScope
from backend.app.models.study_wait import StudyWait
from backend.app.models.user import StudentProfile
from backend.app.routers import users
from backend.app.routers.class_schedules import add_lesson
from backend.app.routers.study_sessions import book_study_session
from backend.app.routers.users import UserRoleUpdate, update_user_role
from backend.app.schemas.attendance import LessonItem
from backend.app.schemas.candidate import CandidateStep, NewCandidate, Registration
from backend.app.schemas.data_request import Conclusion, OwnRequest
from backend.app.schemas.lesson_change import HourChange
from backend.app.schemas.staff_scope import ScopeInput
from backend.app.schemas.call_task import CallResult
from backend.app.schemas.exam_layout import LayoutInput
from backend.app.schemas.study import StudyAssignment, StudySessionCreate
from backend.app.schemas.study_plan import PlanInput
from backend.app.schemas.term import TermChange
from backend.app.schemas.timetable import DraftInput, Publish, WeeklyLesson
from backend.app.services import account_grants, calls, candidates, data_requests, enrolment, exam_layouts, exam_uploads, finance_reminders, lesson_attendance, lesson_changes, second_step, staff_scope, student_import, student_papers, study_assignment, study_waits, terms, timetables
from backend.app.services.study_calendar import ISTANBUL, official_days
from backend.app.tests.test_attendance_accounts import scope

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.skipif(
        os.getenv("DERSHANE_ISOLATED_DB") != "1" or database.engine.url.host not in ("localhost", "127.0.0.1"),
        reason="Sentetik satır commit eder. Yalnız atılabilir yerel test veritabanında açın."),
]
# Children first. Only rows of the synthetic tenant are removed.
TABLES = ("study_plans", "homework_submissions", "homeworks", "practice_exams", "exam_uploads", "exam_layouts", "call_notes", "call_tasks", "study_waits", "timetable_drafts", "lesson_changes", "student_papers", "class_stays", "candidate_events", "candidates", "payments", "notifications", "attendance_corrections", "lesson_marks", "data_requests", "enrolment_files", "installment_reminders", "account_grants", "second_factors", "staff_scopes", "installments", "contracts", "study_session_students", "study_sessions",
          "class_schedules", "student_profiles", "classrooms", "users", "tenants")
PEOPLE = dict(manager=UserRole.MUDUR, teacher=UserRole.OGRETMEN, teacher2=UserRole.OGRETMEN,
              coach=UserRole.OGRENCI_KOCU, pupil=UserRole.OGRENCI, classmate=UserRole.OGRENCI,
              outsider=UserRole.OGRENCI)


class HeldSession(AsyncSession):
    """Real session. With a gate it reports that it reached COMMIT and waits for permission."""

    async def commit(self):
        if gate := self.info.get("gate"):
            reached, release = gate
            reached.set()
            await release.wait()
        await super().commit()


async def attempt(db, work):
    try:
        await work(db)
        await db.commit()
        return 200, ""
    except HTTPException as exc:
        await db.rollback()
        return exc.status_code, exc.detail


@pytest_asyncio.fixture
async def world():
    engine = create_async_engine(database.engine.url, poolclass=NullPool, hide_parameters=True)
    factory = async_sessionmaker(engine, class_=HeldSession, expire_on_commit=False, autoflush=False)
    keys = {name: uuid4() for name in ("t", *PEOPLE, "home", "lab", "contract", "item")}
    tenant = keys["t"]

    async def once(work):
        """Run setup work in its own committed transaction."""
        async with factory() as db:
            await database.bind_tenant(db, tenant)
            result = await work(db)
            await db.commit()
            return result

    async def rows(sql):
        """Read the committed state on a separate connection. Row security limits it to this tenant."""
        async with engine.connect() as conn:
            await scope(conn, tenant)
            return [tuple(row) for row in await conn.execute(text(sql))]

    async def waits(follower, pid, leader_pid):
        """True once PostgreSQL shows the follower blocked by the leader, False if it finishes first."""
        async with engine.connect() as conn:
            while not follower.done():
                if await conn.scalar(text("SELECT :leader = ANY(pg_blocking_pids(:pid))"),
                                     dict(leader=leader_pid, pid=pid)):
                    return True
                await asyncio.wait({follower}, timeout=0.02)
        return False

    async def race(first, second):
        """Return whether the second transaction had to wait, then both outcomes."""
        reached, release = asyncio.Event(), asyncio.Event()
        async with asyncio.timeout(30), factory() as one, factory() as two:
            pids = []
            for db in (one, two):
                await database.bind_tenant(db, tenant)
                # Each connection keeps this transaction, so the pid stays valid until its COMMIT.
                pids.append(await db.scalar(text("SELECT pg_backend_pid(), set_config('lock_timeout', '10s', true)")))
            assert pids[0] != pids[1]
            one.info["gate"] = reached, release
            leader, arrival = asyncio.create_task(attempt(one, first)), asyncio.create_task(reached.wait())
            tasks = [leader, arrival]
            try:
                await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                assert reached.is_set(), f"İlk işlem COMMIT aşamasına ulaşmadı: {leader.result()}"
                follower = asyncio.create_task(attempt(two, second))
                tasks.append(follower)
                waited = await waits(follower, pids[1], pids[0])
                release.set()
                return waited, await leader, await follower
            finally:
                # Both tasks end before their sessions close, also after a timeout or a failed assertion.
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)

    async def seed(db):
        db.add(Tenant(id=tenant, name="Fixture", subdomain=tenant.hex, preferences={"rules": {"weekly": 2}}))
        await db.flush()
        db.add_all(User(id=keys[name], tenant_id=tenant, first_name="Eş", last_name="Zamanlı", role=role,
                        email=f"{keys[name]}@example.com", password_hash="disabled") for name, role in PEOPLE.items())
        db.add_all(Classroom(id=keys[name], tenant_id=tenant, name=name, capacity=20) for name in ("home", "lab"))
        await db.flush()
        db.add_all(StudentProfile(user_id=keys[name], tenant_id=tenant, classroom_id=keys["home"])
                   for name in ("pupil", "classmate"))
        db.add_all(StaffScope(tenant_id=tenant, staff_id=keys[name], everyone=True) for name in ("teacher", "teacher2", "coach"))
        db.add(Contract(id=keys["contract"], tenant_id=tenant, student_id=keys["pupil"], total_amount=1,
                        installment_count=1))
        await db.flush()
        db.add(Installment(id=keys["item"], tenant_id=tenant, contract_id=keys["contract"], installment_number=1,
                           amount=1, due_date=date(2030, 1, 10)))

    try:
        await once(seed)
        async with engine.connect() as conn:
            assert not await conn.scalar(text(
                "SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname = current_user"))
            await scope(conn, None)
            assert await conn.scalar(text("SELECT count(*) FROM users WHERE tenant_id=:t"), {"t": tenant}) == 0
        yield SimpleNamespace(keys=keys, once=once, rows=rows, race=race)
    finally:
        try:
            async with engine.begin() as conn:
                await scope(conn, tenant)
                await conn.execute(text("SELECT set_config('lock_timeout', '10s', true)"))
                for table in TABLES:
                    column = "id" if table == "tenants" else "tenant_id"
                    await conn.execute(text(f"DELETE FROM {table} WHERE {column}=:t"), {"t": tenant})
        finally:
            await engine.dispose()


def person(world, name):
    return SimpleNamespace(id=world.keys[name], tenant_id=world.keys["t"], role=PEOPLE[name])


def study_day():
    day = datetime.now(ISTANBUL).date() + timedelta(days=7)
    while any(day in official_days(day.year, kind) for kind in ("public", "half_day")):
        day += timedelta(days=1)
    return day


def interval(hour):
    start = datetime.combine(study_day(), time(hour), ISTANBUL)
    return dict(subject="Etüt", start_datetime=start, end_datetime=start + timedelta(minutes=45))


def assigning(world, teacher, student, hour=9, room=None, actor="manager"):
    async def work(db):
        await study_assignment.assign(db, person(world, actor), StudyAssignment(
            teacher_id=world.keys[teacher], student_id=world.keys[student],
            classroom_id=world.keys[room] if room else None, **interval(hour)))
    return work


def booking(world, teacher, student, hour=9):
    async def work(db):
        await book_study_session(StudySessionCreate(teacher_id=world.keys[teacher], **interval(hour)),
                                 person(world, student), db)
    return work


def teaching(world, teacher, room):
    async def work(db):
        await add_lesson(WeeklyLesson(
            teacher_id=world.keys[teacher], classroom_id=world.keys[room], subject="Ders",
            day_of_week=study_day().weekday(), start_time=time(9), end_time=time(10)), person(world, "manager"), db)
    return work


def counted(monkeypatch, module):
    """Security events outlive every cleanup by design, so the two tests that would write some only count them."""
    kinds = []
    monkeypatch.setattr(module, "note", lambda db, user, kind, *people, **more: kinds.append(kind))
    return kinds


async def test_installment_is_collected_once(world, monkeypatch):
    events = counted(monkeypatch, finance)

    def paying(receipt):
        async def work(db):
            await manual_pay_installment(world.keys["item"], ManualPaymentRequest(
                payment_method="CASH", provider_ref=receipt), person(world, "manager"), db)
        return work

    waited, winner, loser = await world.race(paying("first"), paying("second"))
    assert waited and winner[0] == 200
    assert loser == (409, "Bu taksit zaten tahsil edilmiş.")
    assert await world.rows("SELECT status::text, payment_provider_ref FROM installments") == [("PAID", "first")]
    assert events == ["payment_recorded"]


async def test_a_count_waits_for_the_payment_being_recorded(world, monkeypatch):
    """Otherwise the payment would belong to no count. A count outlives every cleanup, so this one is not kept."""
    counted(monkeypatch, finance)

    async def paying(db):
        await manual_pay_installment(world.keys["item"], ManualPaymentRequest(payment_method="CASH"), person(world, "manager"), db)

    async def counting(db):
        count = await cash.close(db, person(world, "manager"), CashClose(previous=0, counted=5))
        raise HTTPException(418, count.through)

    waited, winner, (status, through) = await world.race(paying, counting)
    assert waited and winner[0] == 200 and status == 418
    assert await world.rows("SELECT position FROM payments") == [(through,)]


async def test_two_servers_send_one_reminder(world):
    """Every server scans on its own clock, so two scans of the same institution can meet."""
    async def scanning(db):
        await finance_reminders.scan(db, world.keys["t"], date(2030, 1, 10))

    waited, *outcomes = await world.race(scanning, scanning)
    assert waited and outcomes == [(200, ""), (200, "")]
    assert await world.rows("SELECT user_id, stage FROM installment_reminders") == [(world.keys["manager"], "due")]
    assert await world.rows("SELECT user_id, type::text FROM notifications") == [(world.keys["manager"], "REMINDER")]


async def test_last_weekly_right_is_used_once(world):
    """Teacher and hour differ, so only the student's row can serialize the two requests."""
    await world.once(assigning(world, "teacher", "pupil", hour=9))

    waited, winner, loser = await world.race(
        booking(world, "teacher", "pupil", hour=11), booking(world, "teacher2", "pupil", hour=14))
    assert waited and winner[0] == 200
    assert loser == (400, "Öğrencinin haftalık etüt kotası doldu.")
    assert await world.rows("SELECT count(*) FROM study_sessions") == [(2,)]
    assert await world.rows("SELECT count(*) FROM study_sessions WHERE status='PENDING'") == [(1,)]


@pytest.mark.parametrize("teacher, room", [("teacher", None), ("teacher2", "lab")], ids=["teacher", "room"])
async def test_teacher_and_room_are_booked_once(world, teacher, room):
    waited, winner, loser = await world.race(
        assigning(world, "teacher", "pupil", room=room), assigning(world, teacher, "outsider", room=room))
    assert waited and winner[0] == 200
    assert loser == (400, "Öğretmen, öğrenci veya derslik bu saatte başka bir etütte.")
    assert await world.rows("SELECT student_id FROM study_sessions") == [(world.keys["pupil"],)]


async def test_grant_is_consumed_once(world):
    async def prepare(db):
        user = await db.scalar(select(User).where(User.id == world.keys["pupil"]))
        return await account_grants.verify_reset_code(db, user, await account_grants.issue(db, user, "reset"))

    grant = await world.once(prepare)
    assert grant

    async def consume(db):
        await account_grants.consume(db, grant, "reset")

    waited, winner, loser = await world.race(consume, consume)
    assert waited and winner[0] == 200
    assert loser == (400, "Kod geçersiz veya süresi dolmuş.")
    assert await world.rows("SELECT count(*) FROM account_grants") == [(0,)]


@pytest.mark.parametrize("second", ["renew", "close"])
async def test_renewing_device_meets_another_request(world, second):
    """One code renews once. Signing the device out also works while its code is changing."""
    session = uuid4()

    async def owner(db):
        return await db.scalar(select(User).where(User.id == world.keys["pupil"]))

    async def prepare(db):
        return await account_grants.issue(db, await owner(db), "refresh", session_id=session)

    code = await world.once(prepare)

    async def renew(db):
        await account_grants.rotate(db, code, "Chrome")

    async def close(db):
        assert await account_grants.close_sessions(db, await owner(db), only=session) == 1

    waited, winner, loser = await world.race(renew, renew if second == "renew" else close)
    assert waited and winner[0] == 200
    assert loser[0] == (401 if second == "renew" else 200)
    left = [(session, "Chrome")] if second == "renew" else []
    assert await world.rows("SELECT session_id, device FROM account_grants") == left


@pytest.mark.parametrize("kind", ["app", "recovery"])
async def test_second_step_code_opens_one_session(world, kind):
    async def person(db):
        return await db.scalar(select(User).where(User.id == world.keys["manager"]))

    async def prepare(db):
        user = await person(db)
        key = (await second_step.begin(db, user, "Kurum"))["key"].replace(" ", "")
        await db.flush()
        codes = second_step.new_recovery_codes(user, await second_step.factor_of(db, user))
        return codes[0] if kind == "recovery" else second_step.code_at(key, int(time_now()) // second_step.STEP)

    code = await world.once(prepare)

    async def sign_in(db):
        user = await person(db)
        if not second_step.accept(user, await second_step.factor_of(db, user), code):
            raise HTTPException(401, second_step.WRONG)

    waited, winner, loser = await world.race(sign_in, sign_in)
    assert waited and winner[0] == 200 and loser == (401, second_step.WRONG)


@pytest.mark.parametrize("lesson_first", [False, True], ids=["study-first", "lesson-first"])
@pytest.mark.parametrize("teacher, student, room", [
    ("teacher2", "outsider", None),  # Yalnız öğretmen ortak.
    ("teacher", "pupil", None),      # Yalnız öğrencinin kayıtlı sınıfı ortak, etüt odasız.
    ("teacher", "pupil", "lab"),     # Yalnız öğrencinin kayıtlı sınıfı ortak, etüt başka odada.
], ids=["same-teacher", "own-class-no-room", "own-class-other-room"])
async def test_lesson_and_study_never_overlap(world, teacher, student, room, lesson_first):
    study, lesson = assigning(world, teacher, student, room=room), teaching(world, "teacher2", "home")
    waited, winner, loser = await world.race(*((lesson, study) if lesson_first else (study, lesson)))
    saved = await world.rows("SELECT (SELECT count(*) FROM class_schedules), (SELECT count(*) FROM study_sessions)")
    refusal = (400, "Ders programıyla çakışıyor.") if lesson_first else (
        409, "Planlanmış bir etüt veya görüşmeyle çakışıyor.")
    assert (winner[0], loser, saved) == (200, refusal, [(1, 0) if lesson_first else (0, 1)])
    assert waited


async def test_classmates_do_not_block_each_other(world):
    """Sharing a registered class is no conflict, even when one session takes place in that room."""
    waited, *outcomes = await world.race(
        assigning(world, "teacher", "pupil", hour=9), assigning(world, "teacher2", "classmate", hour=11, room="home"))
    assert not waited and outcomes == [(200, ""), (200, "")]
    assert await world.rows("SELECT count(*) FROM study_sessions") == [(2,)]


async def test_booking_does_not_wait_for_a_busy_coach(world):
    """The booking only notifies the coach. That foreign key check must pass the coach's own planning lock."""
    keys = world.keys
    waited, *outcomes = await world.race(
        assigning(world, "coach", "pupil", actor="coach"), booking(world, "teacher", "outsider"))
    assert not waited and outcomes == [(200, ""), (200, "")]
    assert set(await world.rows("SELECT teacher_id, student_id, is_coaching, status::text FROM study_sessions")) == {
        (keys["coach"], keys["pupil"], True, "CONFIRMED"), (keys["teacher"], keys["outsider"], False, "PENDING")}
    assert await world.rows(f"SELECT title FROM notifications WHERE user_id = '{keys['coach']}'") == [
        ("Onay Bekleyen Yeni Etüt",)]


def duty(world, **targets):
    async def work(db):
        await staff_scope.replace(db, world.keys["t"], world.keys["teacher"], ScopeInput(**targets))
    return work


async def test_two_managers_saving_a_duty_never_mix(world):
    """The second save waits and replaces the first as a whole."""
    waited, *outcomes = await world.race(
        duty(world, student_ids={world.keys["pupil"]}, class_branches={"12-A"}), duty(world, student_ids={world.keys["classmate"]}))
    assert waited and outcomes == [(200, ""), (200, "")]
    assert await world.rows(f"SELECT student_id, class_branch, everyone FROM staff_scopes WHERE staff_id = '{world.keys['teacher']}'") == [
        (world.keys["classmate"], None, False)]


async def test_a_duty_is_never_saved_for_a_role_that_just_changed(world, monkeypatch):
    counted(monkeypatch, users)

    async def demote(db):
        await update_user_role(world.keys["teacher"], UserRoleUpdate(role=UserRole.VELI), person(world, "manager"), db)

    waited, winner, loser = await world.race(demote, duty(world, everyone=True))
    assert waited and winner[0] == 200 and loser[0] == 409
    assert await world.rows(f"SELECT 1 FROM staff_scopes WHERE staff_id = '{world.keys['teacher']}'") == []


async def test_a_request_is_sent_once_and_answered_once(world):
    """Two devices send the same request, then two managers answer it differently."""
    student, manager = (SimpleNamespace(**vars(person(world, name)), first_name="Eş", last_name="Zamanlı") for name in ("pupil", "manager"))

    async def send(db):
        await data_requests.apply(db, student, OwnRequest(person_id=student.id, kind="object", detail="İtiraz ediyorum."))

    waited, winner, loser = await world.race(send, send)
    assert waited and winner[0] == 200 and loser[0] == 409 and "yanıt bekleyen" in loser[1]
    (key,), = await world.rows("SELECT id FROM data_requests")

    def answering(accepted, answer):
        async def work(db):
            await data_requests.conclude(db, manager, key, Conclusion(accepted=accepted, answer=answer))
        return work

    waited, winner, loser = await world.race(answering(True, "Kullanımı durdurduk."), answering(False, "Kabul etmiyoruz."))
    assert waited and winner[0] == 200 and loser[0] == 409 and "daha önce" in loser[1]
    assert await world.rows("SELECT state, answer FROM data_requests") == [("answered", "Kullanımı durdurduk.")]


async def test_two_managers_send_the_same_list(world):
    """Both files were sound when they were read. The second one waits, then adds nobody."""
    manager = person(world, "manager")

    async def send(db):
        await student_import.save(db, manager, "liste.csv", "Ad;Soyad;E-posta;Öğrenci No\nListe;Kişisi;liste@example.com;77".encode(), None)

    waited, winner, loser = await world.race(send, send)
    assert waited and winner[0] == 200 and loser[0] == 409 and "Hiçbir öğrenci eklenmedi" in loser[1]
    assert await world.rows("SELECT count(*) FROM student_profiles WHERE student_number = '77'") == [(1,)]


async def test_two_people_mark_the_same_hour(world):
    """The first mark of a student has no row to lock. The second person waits, sees it, and must explain a change."""
    lesson = await world.once(lambda db: add_lesson(WeeklyLesson(
        teacher_id=world.keys["teacher"], classroom_id=world.keys["home"], subject="Fizik", day_of_week=0,
        start_time=time(9), end_time=time(10)), person(world, "manager"), db))

    def mark(who, status, reason=None):
        return lambda db: lesson_attendance.save(db, person(world, who), [LessonItem(
            lesson_id=lesson["id"], day=date(2024, 6, 3), student_id=world.keys["pupil"], status=status, reason=reason)])

    waited, winner, loser = await world.race(mark("teacher", "absent"), mark("manager", "present"))
    assert waited and winner[0] == 200 and loser[0] == 422 and "düzeltme nedenini" in loser[1]
    assert await world.rows("SELECT status FROM lesson_marks") == [("absent",)]
    waited, winner, second = await world.race(mark("teacher", "late", "Geç geldi"), mark("manager", "present", "Gelmişti"))
    assert waited and winner[0] == second[0] == 200
    assert await world.rows("SELECT old_status, new_status FROM attendance_corrections ORDER BY created_at") == [
        ("absent", "late"), ("late", "present")]


async def test_absences_at_the_same_moment_make_one_call(world):
    """Two teachers find the same student absent. Then one call ends while another absence is written."""
    manager, pupil = person(world, "manager"), world.keys["pupil"]
    await world.once(lambda db: db.execute(text("""UPDATE tenants SET preferences = '{"rules": {"absences": 1}}'""")))
    hours = [await world.once(lambda db, hour=hour: add_lesson(WeeklyLesson(
        teacher_id=world.keys["teacher"], classroom_id=world.keys["home"], subject=f"Ders {hour}", day_of_week=0,
        start_time=time(hour), end_time=time(hour, 50)), manager, db)) for hour in (9, 10, 11)]

    def absent(index):
        return lambda db: lesson_attendance.save(db, manager, [LessonItem(
            lesson_id=hours[index]["id"], day=date(2024, 6, 3), student_id=pupil, status="absent")])

    found = "SELECT state, jsonb_array_length(events) FROM call_tasks ORDER BY opened_at"
    waited, *outcomes = await world.race(absent(0), absent(1))
    assert waited and [code for code, _ in outcomes] == [200, 200] and await world.rows(found) == [("open", 2)]
    (key,), = await world.rows("SELECT id FROM call_tasks")
    waited, *outcomes = await world.race(lambda db: calls.result(db, manager, key, CallResult(result="reached", text="Konuşuldu")), absent(2))
    assert waited and [code for code, _ in outcomes] == [200, 200] and await world.rows(found) == [("done", 2), ("open", 1)]


async def test_an_exam_file_is_taken_back_once(world):
    """Two people take the same file back, then one takes a file back while its correction is saved."""
    manager = SimpleNamespace(**vars(person(world, "manager")), first_name="Ece", last_name="Müdür")

    def save(day):
        data = ExamInput(student_id=world.keys["pupil"], title="TYT", exam_date=date(2024, 1, day), topics=[dict(topic="Fizik", correct=5, wrong=0, blank=5)])
        return lambda db: save_exam(data, manager, db)

    def back(key):
        return lambda db: exam_uploads.take_back(db, manager, key, "Yanlış dosya")

    await world.once(save(1))
    (key,), = await world.rows("SELECT id FROM exam_uploads")
    waited, *outcomes = await world.race(back(key), back(key))
    assert waited and [code for code, _ in outcomes] == [200, 409] and await world.rows("SELECT id FROM practice_exams") == []
    await world.once(save(2))
    (key,), = await world.rows("SELECT id FROM exam_uploads WHERE withdrawn_at IS NULL")
    waited, *outcomes = await world.race(back(key), save(2))
    assert waited and [code for code, _ in outcomes] == [200, 200]
    assert await world.rows("SELECT count(*), count(u.withdrawn_at) FROM practice_exams e JOIN exam_uploads u ON u.id = e.upload_id") == [(1, 0)]


async def test_one_suggestion_becomes_one_homework(world):
    """Two people approve the same topic, then one approves while the other takes one of its exams back."""
    manager, pupil = SimpleNamespace(**vars(person(world, "manager")), first_name="Ece", last_name="Müdür"), world.keys["pupil"]
    for day in (1, 2):
        data = ExamInput(student_id=pupil, title="TYT", exam_date=date(2024, 1, day), topics=[dict(topic="Fizik", correct=5, wrong=5, blank=0)])
        await world.once(lambda db, data=data: save_exam(data, manager, db))
    form = PlanInput(topic="Fizik", kind="homework", note="20 soru", due_on=date(2999, 1, 1))

    async def approve(db):
        await approve_plan(pupil, form, manager, db)

    waited, winner, loser = await world.race(approve, approve)
    assert waited and winner[0] == 200 and loser == (409, "Bu konu için süren bir çalışma var. Listeyi yenileyin.")
    counts = "SELECT (SELECT count(*) FROM study_plans), (SELECT count(*) FROM homeworks), (SELECT count(*) FROM homework_submissions)"
    assert await world.rows(counts) == [(1, 1, 1)]
    await world.once(lambda db: db.execute(text("DELETE FROM study_plans")))
    (key,), *_ = await world.rows("SELECT id FROM exam_uploads")
    waited, winner, loser = await world.race(lambda db: exam_uploads.take_back(db, manager, key, "Yanlış dosya"), approve)
    assert waited and winner[0] == 200 and loser[0] == 409 and "artık önerilmiyor" in loser[1]
    assert await world.rows(counts) == [(0, 1, 1)]


async def test_one_file_is_explained_once(world):
    """Two people explain the same file at the same moment. One layout stays and the other person is told."""
    manager = SimpleNamespace(**vars(person(world, "manager")), first_name="Ece", last_name="Müdür")
    rows = [["Ad", "TYT D", "TYT Y", "TYT B"], ["Ece", "5", "1", "4"]]

    def explain(name):
        plan = dict(line=0, student=0, lessons=[dict(name="TYT", correct=1, wrong=2, blank=3)])

        async def work(db):
            await exam_layouts.keep(db, manager, rows, LayoutInput(name=name, plan=plan))
            await db.commit()
        return work

    waited, *outcomes = await world.race(explain("Birinci"), explain("İkinci"))
    assert waited and sorted(code for code, _ in outcomes) == [200, 409]
    assert await world.rows("SELECT name FROM exam_layouts") == [("Birinci",)]


async def test_a_candidate_registers_once(world):
    """Two managers press the button at the same moment. One account and one contract are opened."""
    manager = person(world, "manager")
    offer = dict(kind="offer", text="Liste fiyatı", offer=dict(amount="900", count=3))

    async def ask(db):
        candidate = await candidates.add(db, manager, NewCandidate(first_name="Ece", last_name="Yıldız", phone="0555 000 11 22", source="web"))
        await candidates.step(db, manager, candidate.id, CandidateStep(**offer))
        return candidate.id

    key = await world.once(ask)

    def registering(email):
        async def work(db):
            await candidates.register(db, manager, key, Registration(email=email, first_due_date="2030-01-31"))
        return work

    waited, winner, loser = await world.race(registering("ece@example.com"), registering("yildiz@example.com"))
    assert waited and winner[0] == 200 and loser[0] == 409 and "kapanmış" in loser[1]
    assert await world.rows("SELECT email FROM users WHERE first_name = 'Ece'") == [("ece@example.com",)]
    assert await world.rows("SELECT count(*) FROM installments i JOIN candidates c ON c.state = 'won' JOIN contracts k ON k.id = i.contract_id AND k.student_id = c.student_id") == [(3,)]


async def test_two_managers_move_the_same_class(world):
    """The second one finds the students already in the new class. Their past is written down once."""
    manager = person(world, "manager")
    change = TermChange(student_ids={world.keys["pupil"], world.keys["classmate"]}, action="continue", classroom_id=world.keys["lab"])

    async def move(db):
        await terms.apply(db, manager, change)

    waited, winner, loser = await world.race(move, move)
    assert waited and winner[0] == 200 and loser[0] == 409 and "Zaten bu sınıfta" in loser[1]
    assert await world.rows("SELECT class_name, outcome FROM class_stays") == [("home", "moved")] * 2
    assert await world.rows("SELECT class_branch FROM student_profiles") == [("lab",)] * 2


async def test_one_teacher_is_not_given_two_lessons_at_once(world):
    """Two managers find the same free teacher for two classes. The second one waits and is told."""
    manager, day = person(world, "manager"), datetime.now(ISTANBUL).date() + timedelta(days=7)
    while day in official_days(day.year, "public"):
        day += timedelta(days=1)
    lessons = [uuid4(), uuid4()]

    async def timetable(db):
        db.add_all(ClassSchedule(id=lesson, tenant_id=manager.tenant_id, classroom_id=world.keys[room], teacher_id=world.keys["teacher"],
                                 subject="Fizik", day_of_week=day.weekday(), start_time=time(start), end_time=time(start + 1))
                   for lesson, room, start in zip(lessons, ("home", "lab"), (9, 11)))

    def give(lesson, **more):
        async def work(db):
            await lesson_changes.change(db, manager, lesson, day, HourChange(action="change", teacher_id=world.keys["teacher2"], **more))
        return work

    await world.once(timetable)
    same_hour = datetime.combine(day, time(9, 30), ISTANBUL)
    waited, winner, loser = await world.race(give(lessons[0]), give(lessons[1], start_datetime=same_hour))
    assert waited and winner[0] == 200 and loser == (409, "Eş Zamanlı bu saatte home sınıfında Fizik dersinde.")
    assert await world.rows("SELECT lesson_id FROM lesson_changes") == [(lessons[0],)]


async def test_a_kept_hour_is_given_once(world):
    """The one it is kept for is faster or slower than somebody else. Either way one student has the hour."""
    keys, day = world.keys, datetime.now(ISTANBUL).date() + timedelta(days=7)
    while day in official_days(day.year, "public"):
        day += timedelta(days=1)
    start = datetime.combine(day, time(14), ISTANBUL)
    pupil, classmate, manager = (person(world, name) for name in ("pupil", "classmate", "manager"))

    async def line(db):
        db.add_all(StudyWait(id=keys["item"] if who is pupil else keys["lab"], tenant_id=keys["t"], student_id=who.id, teacher_id=keys["teacher"],
                             subject="Optik", start_datetime=start, end_datetime=start + timedelta(hours=1)) for who in (pupil, classmate))

    async def ask(db):
        await study_waits.advance(db, keys["t"], keys["teacher"])

    async def take(db):
        await study_waits.accept(db, pupil, keys["item"])

    async def leave(db):
        await study_waits.leave(db, pupil, keys["item"])

    async def book(db):
        await study_assignment.book(db, keys["t"], keys["outsider"], StudySessionCreate(
            teacher_id=keys["teacher"], subject="Fen", start_datetime=start + timedelta(minutes=30), end_datetime=start + timedelta(minutes=90)))

    async def take_next(db):
        await study_waits.accept(db, classmate, keys["lab"])

    offers = "SELECT count(*) FROM study_waits WHERE offered_until IS NOT NULL AND outcome IS NULL"
    await world.once(line)
    waited, *outcomes = await world.race(ask, ask)
    assert waited and outcomes == [(200, ""), (200, "")] and await world.rows(offers) == [(1,)]
    assert await world.rows("SELECT count(*) FROM notifications") == [(1,)]
    waited, winner, loser = await world.race(take, book)
    assert waited and winner[0] == 200 and loser[0] == 400
    assert await world.rows("SELECT student_id FROM study_sessions") == [(keys["pupil"],)]

    await world.once(lambda db: db.execute(text("DELETE FROM study_sessions")))
    await world.once(lambda db: db.execute(text("UPDATE study_waits SET outcome = NULL, offered_until = CASE WHEN id = :i THEN now() + interval '1 hour' END"),
                                           dict(i=keys["item"])))
    waited, winner, loser = await world.race(take, take)
    assert waited and winner[0] == 200 and loser == (404, "Sıra kaydı bulunamadı. Sayfayı yenileyin.")
    await world.once(lambda db: db.execute(text("DELETE FROM study_sessions")))
    await world.once(lambda db: db.execute(text("UPDATE study_waits SET outcome = NULL")))
    waited, winner, loser = await world.race(leave, take_next)
    assert waited and winner[0] == loser[0] == 200  # Who waited for the one in front is asked and answers in the same moment.
    assert await world.rows("SELECT student_id FROM study_sessions") == [(keys["classmate"],)]


async def test_one_new_timetable_begins(world):
    """Two managers open a draft at once and publish it at once. A booking that waited sees the new lessons."""
    manager, day = person(world, "manager"), datetime.now(ISTANBUL).date() + timedelta(days=7)
    while day in official_days(day.year, "public"):
        day += timedelta(days=1)

    async def start(db):
        await timetables.start(db, manager, None)

    async def publish(db):
        await timetables.publish(db, manager, Publish(version=2, starts_on=day))

    async def add(db):
        await add_lesson(lesson, manager, db)

    waited, winner, loser = await world.race(start, start)
    assert waited and winner[0] == 200 and loser == (409, "Zaten bir taslak var. Görmek için sayfayı yenileyin.")
    lesson = WeeklyLesson(teacher_id=world.keys["teacher"], classroom_id=world.keys["home"], subject="Fizik", day_of_week=day.weekday(),
                          start_time=time(9), end_time=time(10))
    await world.once(lambda db: timetables.write(db, manager, DraftInput(version=1, lessons=[lesson.model_dump()])))
    waited, winner, loser = await world.race(publish, publish)
    assert waited and winner[0] == 200 and loser == (404, "Taslak bulunamadı. Sayfayı yenileyin.")
    assert await world.rows("SELECT subject, starts_on, ends_on FROM class_schedules") == [("Fizik", day, None)]

    lesson.start_time, lesson.end_time = time(11), time(12)
    await world.once(lambda db: timetables.start(db, manager, day))
    await world.once(lambda db: timetables.write(db, manager, DraftInput(version=1, lessons=[lesson.model_dump()])))
    waited, winner, loser = await world.race(publish, add)
    assert waited and winner[0] == 200 and loser == (409, "Öğretmen veya derslik bu saatte dolu.")
    assert await world.rows("SELECT start_time, starts_on, ends_on FROM class_schedules") == [(time(11), day, None)]


async def test_two_managers_take_the_same_paper(world):
    """The second one finds the row of the first. One paper, and the first one is named as the person who took it."""
    manager = person(world, "manager")

    async def ask(db):
        tenant = await db.get(Tenant, manager.tenant_id)
        tenant.preferences = dict(papers=dict(kinds=[dict(key="0a1b2c3d", title="Öğrenim belgesi")]))

    async def take(db):
        await student_papers.mark(db, manager, world.keys["pupil"], "0a1b2c3d", "received")

    await world.once(ask)
    waited, *answers = await world.race(take, take)
    assert waited and [status for status, _ in answers] == [200, 200]
    assert await world.rows("SELECT title, state FROM student_papers") == [("Öğrenim belgesi", "received")]


async def test_two_managers_work_on_one_file(world):
    """It is opened once, and steps that are marked at the same moment are both kept."""
    manager, pupil = person(world, "manager"), world.keys["pupil"]
    today = datetime.now(ISTANBUL).date()

    async def write_lists(db):
        tenant = await db.get(Tenant, manager.tenant_id)
        tenant.preferences = dict(enrolment=dict(leave=[dict(title="Birinci"), dict(title="İkinci")]))

    async def start(db):
        await enrolment.start(db, manager, pupil, "leave", today)

    await world.once(write_lists)
    waited, winner, loser = await world.race(start, start)
    assert waited and winner[0] == 200 and loser[0] == 409 and "zaten var" in loser[1]
    (file,), = await world.rows("SELECT id FROM enrolment_files")

    def marking(number):
        async def work(db):
            await enrolment.mark(db, manager, file, number, "done")
        return work

    waited, winner, loser = await world.race(marking(0), marking(1))
    assert waited and winner[0] == loser[0] == 200
    assert await world.rows("""SELECT steps->0->>'state', steps->1->>'state', finished_at IS NOT NULL
        FROM enrolment_files""") == [("done", "done", True)]
