"""Erasing what the institution keeps about one person.

Two things stay on purpose. Records the law asks for (usually contracts) keep the name until their period ends. The
history and the security events cannot be changed by anybody, and once the name is gone they point to nobody.

Each erasure is a security event without personal data. deploy/backup.py copies those events next to the backups, and
reapply_erasures.py repeats them after an older backup is restored.
"""
import re
from datetime import datetime, timezone
from secrets import token_urlsafe
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select, text
from starlette.concurrency import run_in_threadpool

from ..core.config import APP_TZ
from ..core.data_inventory import INVENTORY
from ..models import Tenant, User, UserRole
from ..models.security_event import SecurityEvent
from ..schemas.institution import DataRecord
from ..security import hash_password
from . import candidates, homework_files
from .planning import full_name

EVENT = "data_erased"
OF_CONTRACTS = "contract_id IN (SELECT id FROM contracts WHERE tenant_id = {t} AND student_id = {p})"
# The link that says which parent owes or paid. It lasts as long as the contract it explains.
PAYING = ("payer AND EXISTS (SELECT FROM contracts c WHERE c.tenant_id = student_parents.tenant_id "
          "AND c.student_id = student_parents.student_id)")
# What belongs to a person in each kind of data, in the order in which it can be deleted. Work that staff did for
# students is the students' data and stays.
PARTS = {
    "education": (
        ("student_risk_logs", "student_id = {p}"), ("practice_exams", "student_id = {p}"), ("personal_exams", "student_id = {p}"), ("study_plans", "student_id = {p}"),
        ("teacher_note_recipients", "parent_id = {p}"), ("teacher_notes", "student_id = {p}"), ("homework_submissions", "student_id = {p}")),
    "lessons": (
        ("study_sessions", "student_id = {p} OR group_member_id = {p}"), ("study_session_students", "student_id = {p}"), ("study_waits", "student_id = {p}"),
        ("call_notes", "task_id IN (SELECT id FROM call_tasks WHERE tenant_id = {t} AND student_id = {p})"), ("call_tasks", "student_id = {p}"),
        ("lesson_marks", "student_id = {p}"), ("attendance_corrections", "student_id = {p}"), ("class_stays", "student_id = {p}")),
    "staff": (
        ("teacher_availabilities", "teacher_id = {p}"), ("teacher_leaves", "teacher_id = {p}"),
        ("staff_scopes", "staff_id = {p} OR student_id = {p}")),
    "money": (
        ("student_parents", "(student_id = {p} OR parent_id = {p}) AND " + PAYING),
        ("installment_reminders", "user_id = {p} OR installment_id IN (SELECT id FROM installments WHERE " + OF_CONTRACTS + ")"),
        ("payments", "installment_id IN (SELECT id FROM installments WHERE " + OF_CONTRACTS + ")"),
        ("installments", OF_CONTRACTS), ("contracts", "student_id = {p}"), ("enrolment_files", "student_id = {p}")),
    "family": (
        ("student_parents", "(student_id = {p} OR parent_id = {p}) AND NOT (" + PAYING + ")"),
        ("candidate_events", "candidate_id IN (SELECT id FROM candidates WHERE tenant_id = {t} AND student_id = {p})"),
        ("candidates", "student_id = {p}")),
    "papers": (("student_papers", "student_id = {p}"),),
    "messages": (
        ("notifications", "user_id = {p} OR student_id = {p} OR reference_id = {p}"), ("device_tokens", "user_id = {p}"),
        ("deliveries", "user_id = {p}")),
    "security": (("account_grants", "user_id = {p}"), ("second_factors", "user_id = {p}")),
}
CONTACT, IDENTITY = "contact", "identity"  # Everything but the name, or the name as well.
LAWFUL = ("law", "claim")
GONE = ("Silinen", "kişi")
LAST_PAYMENT = """(SELECT max(greatest(i.paid_at, i.due_date)) FROM installments i JOIN contracts c ON c.id = i.contract_id
    WHERE i.tenant_id = u.tenant_id AND c.tenant_id = u.tenant_id AND (c.student_id = u.id OR c.student_id IN (
        SELECT student_id FROM student_parents WHERE tenant_id = u.tenant_id AND parent_id = u.id AND payer)))"""


def describe(parts):
    if IDENTITY in parts:
        return "Adıyla birlikte bütün kayıtları"
    return ", ".join("İletişim bilgileri" if part == CONTACT else INVENTORY[part]["title"] for part in parts)


async def rules_of(db, tenant_id):
    tenant = await db.get(Tenant, tenant_id)
    return DataRecord(**tenant.preferences.get("data", {})).rules


def held(part):
    """SQL: is anything of this kind left about user `u`?"""
    return "(" + " OR ".join(f"EXISTS (SELECT FROM {table} WHERE tenant_id = u.tenant_id AND ({where.format(t='u.tenant_id', p='u.id')}))"
                             for table, where in PARTS[part]) + ")"


def until(part, rule):
    """SQL: the day on which the period for user `u` is over. Commercial and tax law count from the next new year."""
    start = "(coalesce(u.left_at, now()) AT TIME ZONE 'Europe/Istanbul')::date"
    if part == "money":
        start = f"greatest({start}, {LAST_PAYMENT})"
    if rule.basis in LAWFUL:
        start = f"(date_trunc('year', {start}) + interval '1 year')"
    return f"({start} + make_interval(years => {rule.years:d}))::date"


async def person_of(db, tenant_id, person_id, *, lock=False):
    query = select(User).where(User.id == person_id, User.tenant_id == tenant_id, User.is_deleted.is_(False))
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    person = await db.scalar(query)
    if person is None:
        raise HTTPException(404, "Kişi bulunamadı veya verileri silinmiş.")
    return person


async def ask(db, sql, person, **values):
    return await db.execute(text(sql.format(t=":t", p=":p")), dict(t=person.tenant_id, p=person.id, **values))


async def count(db, person):
    """{part: rows}"""
    found = {}
    for part, tables in PARTS.items():
        found[part] = sum([(await ask(db, f"SELECT count(*) FROM {table} WHERE tenant_id = {{t}} AND ({where})", person)).scalar()
                           for table, where in tables])
    return found


async def lonely_parents(db, student, *, payers):
    """Parents whose only child here is this student. Without the student their accounts have no purpose."""
    others = "" if payers else f"""AND NOT EXISTS (SELECT FROM student_parents WHERE tenant_id = users.tenant_id
        AND parent_id = users.id AND student_id = :child AND {PAYING})"""
    return list(await db.scalars(select(User).where(
        User.tenant_id == student.tenant_id, User.role == UserRole.VELI, User.is_deleted.is_(False),
        text(f"""EXISTS (SELECT FROM student_parents l WHERE l.tenant_id = users.tenant_id AND l.parent_id = users.id AND l.student_id = :child)
            AND NOT EXISTS (SELECT FROM student_parents l WHERE l.tenant_id = users.tenant_id AND l.parent_id = users.id
                            AND l.student_id <> :child AND NOT l.is_deleted) {others}""").bindparams(child=student.id),
    ).order_by(User.first_name, User.id)))


async def obstacles(db, person):
    """Why nothing can be erased yet, in words the manager can act on."""
    if person.role == UserRole.MUDUR:
        return ["Müdür hesabının verileri buradan silinemez. Önce başka bir müdür bu kişinin görevini değiştirmeli."]
    found = []

    async def any_of(sql):
        return (await ask(db, f"SELECT EXISTS ({sql})", person)).scalar()

    if person.role == UserRole.OGRENCI:
        if person.is_active:
            found.append("Öğrenci hâlâ kayıtlı. Önce Öğrenciler sayfasından hesabını pasifleştirin.")
        if await any_of(f"SELECT FROM installments WHERE tenant_id = {{t}} AND NOT is_deleted AND status <> 'PAID' AND {OF_CONTRACTS}"):
            found.append("Ödenmemiş taksit var. Alacak kapanmadan kayıtlar silinemez.")
        if await any_of(f"""SELECT FROM payments WHERE tenant_id = {{t}} AND installment_id IN (SELECT id FROM installments WHERE {OF_CONTRACTS})
                AND position > (SELECT max(through) FROM cash_counts WHERE tenant_id = {{t}})"""):
            found.append("Öğrencinin gün sonu sayımına girmemiş tahsilatı var. Önce Finans sayfasında gün sonunu kapatın.")
    elif person.role == UserRole.VELI:
        if await any_of("""SELECT FROM student_parents l JOIN users s ON s.tenant_id = l.tenant_id AND s.id = l.student_id
                WHERE l.tenant_id = {t} AND l.parent_id = {p} AND NOT l.is_deleted AND s.is_active AND NOT s.is_deleted"""):
            found.append("Veli hâlâ kayıtlı bir öğrenciye bağlı. Önce öğrencinin bilgilerinden bağını kaldırın.")
    elif await any_of("""SELECT FROM class_schedules WHERE tenant_id = {t} AND teacher_id = {p}
            AND (ends_on IS NULL OR ends_on > (now() AT TIME ZONE 'Europe/Istanbul')::date)""") or await any_of(
            "SELECT FROM study_sessions WHERE tenant_id = {t} AND teacher_id = {p} AND status <> 'CANCELLED' AND end_datetime > now()"):
        found.append("Bu kişinin ders programında veya gelecek etütlerinde kaydı var. Önce bunları devredin veya kaldırın.")
    return found


async def plan(db, person):
    """What a request to erase would do today."""
    rules, rows, blocked = await rules_of(db, person.tenant_id), await count(db, person), await obstacles(db, person)
    steps = []
    for part, found in rows.items():
        rule, end = getattr(rules, part), None
        if found and (rule.basis in LAWFUL or part == "money" and rule.basis is None):
            if rule.basis is None or rule.years is None:
                blocked.append(f"Önce Kurum Ayarları > Veri envanteri bölümünde “{INVENTORY[part]['title']}” için hukuki dayanağı ve "
                               "saklama süresini belirleyin.")
            else:
                end = (await ask(db, f"SELECT {until(part, rule)} FROM users u WHERE u.tenant_id = {{t}} AND u.id = {{p}}", person)).scalar()
                end = end if end > datetime.now(APP_TZ).date() else None
        steps.append(dict(part=part, title=INVENTORY[part]["title"], rows=found, keep_until=end))
    kept = {step["part"] for step in steps if step["keep_until"]}
    parents = await lonely_parents(db, person, payers="money" not in kept) if person.role == UserRole.OGRENCI else []
    return dict(person_id=person.id, name=full_name(person.first_name, person.last_name), obstacles=blocked, steps=steps,
                keeps_name=bool(kept), parents=[full_name(parent.first_name, parent.last_name) for parent in parents])


async def erase(db, person, parts, *, actor_id, event=None):
    """Delete these parts and write the event. The caller holds the row lock, commits, then calls `drop_files`."""
    now, parts = datetime.now(timezone.utc), set(parts)
    if parts & {CONTACT, IDENTITY}:
        parts.add("security")  # Nobody can sign in to this account any more.
    files = []
    for part, table in (("education", "homework_submissions"), ("papers", "student_papers")):
        if part in parts:
            files += [(person.tenant_id, row.file_id) for row in await ask(
                db, f"SELECT file_id FROM {table} WHERE tenant_id = {{t}} AND student_id = {{p}} AND file_id IS NOT NULL", person)]
    if "lessons" in parts:
        # A group goes on with its other members. A meeting of this person alone goes away with them.
        await ask(db, """UPDATE study_sessions s SET group_member_id = (SELECT m.student_id FROM study_session_students m
            WHERE m.tenant_id = s.tenant_id AND m.session_id = s.id AND m.student_id <> {p} ORDER BY m.student_id LIMIT 1)
            WHERE s.tenant_id = {t} AND s.group_member_id = {p} AND EXISTS (SELECT FROM study_session_students m
            WHERE m.tenant_id = s.tenant_id AND m.session_id = s.id AND m.student_id <> {p})""", person)
        await ask(db, """UPDATE teacher_note_recipients SET study_session_id = NULL WHERE tenant_id = {t} AND study_session_id IN (
            SELECT id FROM study_sessions WHERE tenant_id = {t} AND (student_id = {p} OR group_member_id = {p}))""", person)
    for part, tables in PARTS.items():
        for table, where in tables if part in parts else ():
            await ask(db, f"DELETE FROM {table} WHERE tenant_id = {{t}} AND ({where})", person)
    if "family" in parts:
        await ask(db, "UPDATE student_profiles SET emergency_name = NULL, emergency_phone = NULL WHERE tenant_id = {t} AND user_id = {p}", person)
    if parts & {CONTACT, IDENTITY}:
        # Notifications of other people can say the name. One that belongs to another student is about a namesake.
        # Whole names only, and compared here: the server's word boundaries depend on its language and miss Turkish letters.
        name = full_name(person.first_name, person.last_name)
        whole = re.compile(rf"(?<!\w){re.escape(name)}(?!\w)")
        for row in (await ask(db, """SELECT id, message FROM notifications
                WHERE tenant_id = {t} AND student_id IS NULL AND strpos(message, :name) > 0""", person, name=name)).all():
            await ask(db, "UPDATE notifications SET message = :message WHERE tenant_id = {t} AND id = :id", person,
                      id=row.id, message=whole.sub(" ".join(GONE), row.message))
        await ask(db, """UPDATE data_requests SET detail = NULL, requester_name = NULL, answer = NULL
            WHERE tenant_id = {t} AND (person_id = {p} OR requester_id = {p})""", person)
        for table in ("student_profiles", "teacher_profiles"):
            await ask(db, f"DELETE FROM {table} WHERE tenant_id = {{t}} AND user_id = {{p}}", person)
        values = dict(email=f"{person.id.hex}@silindi.invalid", phone=None, fcm_token=None, email_verified=False, is_active=False,
                      password_hash=await run_in_threadpool(hash_password, token_urlsafe(32)), left_at=person.left_at or now,
                      erased_at=person.erased_at or now, session_version=person.session_version + 1)
        if IDENTITY in parts:
            values |= dict(first_name=GONE[0], last_name=GONE[1], tc_no=None, is_deleted=True, deleted_at=now)
        for field, value in values.items():
            setattr(person, field, value)
    db.add(SecurityEvent(tenant_id=person.tenant_id, kind=EVENT, actor_id=actor_id, subject_id=person.id,
                         detail=",".join(sorted(parts)), **event or {}))
    await db.flush()
    return files


async def erase_parents(db, student, *, payers, actor_id):
    files = []
    for parent in await lonely_parents(db, student, payers=payers):
        files += await erase(db, await person_of(db, student.tenant_id, parent.id, lock=True), {*PARTS, IDENTITY}, actor_id=actor_id)
    return files


async def drop_files(files):
    for tenant_id, file in files:
        await run_in_threadpool(homework_files._remove, homework_files.ROOT / tenant_id.hex / file.hex)


async def erase_on_request(db, actor, person_id, *, parents):
    """Erase all that may be erased today. Returns the answer for the person and the files to drop after the commit."""
    person = await person_of(db, actor.tenant_id, person_id, lock=True)
    steps = await plan(db, person)
    if steps["obstacles"]:
        raise HTTPException(409, steps["obstacles"][0])
    kept = [step for step in steps["steps"] if step["keep_until"]]
    parts = {step["part"] for step in steps["steps"] if not step["keep_until"]} | {CONTACT if kept else IDENTITY}
    files = []
    if parents and person.role == UserRole.OGRENCI:
        files = await erase_parents(db, person, payers="money" in parts, actor_id=actor.id)
    files += await erase(db, person, parts, actor_id=actor.id)
    answer = "Kişisel verileriniz silindi."
    if kept:
        answer += " Yasal saklama süresi dolmadığı için şimdilik silinmeyenler: " + ", ".join(
            f"{step['title']} ({step['keep_until']:%d.%m.%Y} tarihine kadar)" for step in kept) + "."
    return answer, files


async def expired(db, tenant_id, person_id=None, limit=100):
    """People who left and still have records whose period, as the institution set it, is over."""
    rules = await rules_of(db, tenant_id)
    due = {part: f"({until(part, rule)} <= (now() AT TIME ZONE 'Europe/Istanbul')::date AND {held(part)})"
           for part in PARTS if (rule := getattr(rules, part)).years is not None}
    if rules.identity.years is not None:
        anything = " OR ".join(held(part) for part in PARTS)
        due[IDENTITY] = (f"({until(IDENTITY, rules.identity)} <= (now() AT TIME ZONE 'Europe/Istanbul')::date "
                         f"AND (u.erased_at IS NULL OR NOT ({anything})))")
    if not due:
        return []
    rows = await db.execute(text(f"""SELECT * FROM (
        SELECT u.id, u.first_name, u.last_name, u.role::text AS role, u.left_at, {', '.join(f'{sql} AS {part}' for part, sql in due.items())}
        FROM users u WHERE u.tenant_id = :t AND NOT u.is_deleted AND NOT u.is_active AND u.left_at IS NOT NULL AND u.role <> 'MUDUR'
          AND (CAST(:p AS uuid) IS NULL OR u.id = :p)) found
        WHERE {' OR '.join(due)} ORDER BY left_at, id LIMIT :limit"""), dict(t=tenant_id, p=person_id, limit=limit))
    return [dict(person_id=row["id"], name=full_name(row["first_name"], row["last_name"]), role=row["role"], left_at=row["left_at"],
                 parts=[dict(part=part, title=INVENTORY[part]["title"]) for part in due if row[part]]) for row in rows.mappings()]


async def erase_expired(db, actor, person_id):
    person = await person_of(db, actor.tenant_id, person_id, lock=True)
    due = await expired(db, actor.tenant_id, person_id)
    if not due:
        raise HTTPException(409, "Bu kişinin saklama süresi dolmuş kaydı yok. Listeyi yenileyin.")
    if blocked := await obstacles(db, person):
        raise HTTPException(409, blocked[0])
    parts = {entry["part"] for entry in due[0]["parts"]}
    rest = [part for part, found in (await count(db, person)).items() if found and part not in {*parts, "security"}]
    if rest and IDENTITY in parts:
        parts = parts - {IDENTITY} | {CONTACT}
    elif not rest and person.erased_at:
        parts.add(IDENTITY)  # The name stayed only for the records that go away now.
    files = []
    if parts & {CONTACT, IDENTITY} and person.role == UserRole.OGRENCI:
        files = await erase_parents(db, person, payers="money" in parts, actor_id=actor.id)
    files += await erase(db, person, parts, actor_id=actor.id)
    await db.commit()
    await drop_files(files)


async def reapply(db, entry):
    """Repeat one erasure from the list kept next to the backups. Returns whether it had to be repeated."""
    event, tenant_id = UUID(entry["id"]), UUID(entry["tenant"])
    if await db.scalar(select(SecurityEvent.id).where(SecurityEvent.id == event, SecurityEvent.tenant_id == tenant_id)):
        return False
    actor = entry["actor"] and await db.scalar(select(User.id).where(User.id == UUID(entry["actor"]), User.tenant_id == tenant_id))
    if entry["person"] is None:  # A candidate never had an account.
        await candidates.drop(db, tenant_id, [UUID(entry["parts"].removeprefix(candidates.ERASED))])
        db.add(SecurityEvent(id=event, tenant_id=tenant_id, kind=EVENT, actor_id=actor, detail=entry["parts"],
                             created_at=datetime.fromisoformat(entry["at"])))
        await db.commit()
        return True
    person = await db.scalar(select(User).where(User.id == UUID(entry["person"]), User.tenant_id == tenant_id).with_for_update())
    if person is None:  # The account was opened after this backup, so the backup holds nothing about the person.
        return False
    files = await erase(db, person, entry["parts"].split(","), actor_id=actor,
                        event=dict(id=event, created_at=datetime.fromisoformat(entry["at"])))
    await db.commit()
    await drop_files(files)
    return True
