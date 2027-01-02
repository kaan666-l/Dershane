"""Bulk student files. Every row is given a verdict first, then only what the manager approved is saved.

Uploading a file again adds nobody twice, and a row with a problem is set apart with its reason.
"""
import json
import re
from datetime import datetime, timezone
from hashlib import sha256
from secrets import token_urlsafe
from uuid import uuid4

from fastapi import HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import EmailStr, TypeAdapter, ValidationError
from sqlalchemy import and_, select
from sqlalchemy.exc import IntegrityError

from ..models import Classroom, StudentParent, StudentProfile, User, UserRole
from ..schemas.student_import import NUMBER
from ..security import get_password_hash
from .bulk_exams import name_key
from .enrolment import joined
from .exam_files import fail, fold, text_rows
from .planning import full_name
from .security_events import note
from .student_files import COLUMNS

EMAIL = TypeAdapter(EmailStr)
MAX_ROWS = 500
REQUIRED = ("first", "last", "email")
PARENT = ("parent_first", "parent_last", "parent_email")
SIZES = dict(first=100, last=100, email=320, grade=20, number=20, parent_first=100, parent_last=100, parent_email=320, parent_phone=25)
PHONE = re.compile(r"\+?[0-9][0-9 ()-]{6,}")
DATE = re.compile(r"\d\d\.\d\d\.\d{4}")


def labels(keys):
    return ", ".join(COLUMNS[key] for key in keys)


def columns_of(header):
    keys = {fold(label): key for key, label in COLUMNS.items()}
    while header and not header[-1]:
        header = header[:-1]
    found = [keys.get(fold(cell)) for cell in header]
    if None in found:
        fail(f"“{header[found.index(None)][:40]}” başlığı tanınmadı. Örnek dosyadaki başlıkları kullanın.")
    if len(set(found)) != len(found):
        fail("Aynı başlık iki kez yazılmış.")
    if missing := [key for key in REQUIRED if key not in found]:
        fail(f"Dosyada şu başlıklar eksik: {labels(missing)}. Örnek dosyadaki başlıkları kullanın.")
    return found


def defect(row):
    """What is wrong with the row itself. Also writes the e-mail addresses the way they are stored."""
    for key, value in row.items():
        if len(value) > SIZES[key]:
            return f"{COLUMNS[key]} en çok {SIZES[key]} karakter olabilir."
        if not value.isprintable() or key != "parent_phone" and value.startswith(("=", "+", "-", "@")):
            return f"{COLUMNS[key]} geçersiz bir karakterle başlıyor veya görünmeyen karakter içeriyor."
    if missing := [key for key in REQUIRED if not row[key]]:
        return f"Eksik bilgi: {labels(missing)}."
    if any(row[key] for key in (*PARENT, "parent_phone")) and (missing := [key for key in PARENT if not row[key]]):
        return f"Veli için eksik bilgi: {labels(missing)}."
    if row["number"] and not re.match(NUMBER, row["number"]):
        return "Öğrenci No yalnız harf, rakam, tire, nokta ve eğik çizgi içerebilir."
    if DATE.fullmatch(row["grade"]):
        return "Sınıf bir tarihe dönüşmüş. Hücreyi metin biçiminde yazın, örneğin 12-1."
    for key in ("email", "parent_email"):
        try:
            row[key] = row[key] and EMAIL.validate_python(row[key]).lower()
        except ValidationError:
            return f"{COLUMNS[key]} geçersiz."
    if row["parent_phone"] and not PHONE.fullmatch(row["parent_phone"]):
        return "Veli Telefonu geçersiz. Örneğin 0555 000 00 00."
    return None


def parse_students(filename, data):
    kind = filename.lower().rpartition(".")[2]
    if kind not in ("xlsx", "csv"):
        fail("Yalnız .xlsx ve .csv dosyaları yüklenebilir.", 415)
    try:
        lines = text_rows(kind, data, MAX_ROWS + 1)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(400, "Dosya okunamadı. Örnek dosyayı ve biçimi kontrol edin.") from exc
    keys = columns_of(lines[0] if lines else [])
    rows = []
    for line, cells in enumerate(lines[1:], start=2):
        if any(cells):
            row = dict.fromkeys(COLUMNS, "") | dict(zip(keys, cells))
            reason = "Başlıktan fazla sütun var." if any(cells[len(keys):]) else defect(row)
            rows.append(row | dict(line=line, status="invalid" if reason else "new", reason=reason, person=None, parent_id=None))
    if not rows:
        fail("Dosyada öğrenci satırı bulunamadı.")
    compare(rows)
    return rows


def compare(rows):
    """Problems between the rows of one file. The first of two clashing rows stays."""
    pupils = {row["email"]: row["line"] for row in reversed(rows) if row["status"] == "new"}
    emails, numbers, names, parents = {}, {}, {}, {}
    for row in rows:
        if row["status"] != "new":
            continue
        name, parent = name_key(full_name(row["first"], row["last"])), name_key(full_name(row["parent_first"], row["parent_last"]))
        reason = None
        if row["email"] in emails:
            reason = f"E-posta {emails[row['email']]}. satırdakiyle aynı."
        elif row["number"] in numbers:
            reason = f"Öğrenci No {numbers[row['number']]}. satırdakiyle aynı."
        elif row["parent_email"] in pupils:
            reason = f"Veli E-postası {pupils[row['parent_email']]}. satırdaki öğrencinin e-postasıyla aynı."
        elif parents.get(row["parent_email"], parent) != parent:
            reason = "Veli E-postası dosyada başka bir adla da yazılmış."
        if reason:
            row.update(status="invalid", reason=reason)
            continue
        if name in names:
            row.update(status="similar", reason=f"{names[name]}. satırda aynı adda bir öğrenci var.")
        emails[row["email"]], names[name] = row["line"], row["line"]
        if row["number"]:
            numbers[row["number"]] = row["line"]
        if row["parent_email"]:
            parents[row["parent_email"]] = parent


def match(rows, people):
    """Compare the sound rows with the people of the institution."""
    def name_of(person):
        return full_name(person.first_name, person.last_name)

    by_email = {person.email.lower(): person for person in people}
    by_number = {person.student_number: person for person in people if person.student_number}
    by_name = {name_key(name_of(person)): person for person in people if person.role == UserRole.OGRENCI and not person.is_deleted}
    for row in rows:
        if row["status"] == "invalid":
            continue
        name = name_key(full_name(row["first"], row["last"]))
        person, holder = by_email.get(row["email"]), by_number.get(row["number"])
        status, reason = row["status"], row["reason"]
        if person and (person.role != UserRole.OGRENCI or person.is_deleted):
            status, reason = "conflict", "Bu e-posta kurumda başka bir hesapta kullanılıyor."
        elif person and name_key(name_of(person)) != name:
            status, reason = "conflict", f"Bu e-posta {name_of(person)} adlı öğrencide kayıtlı."
        elif holder and holder is not person and (person or name_key(name_of(holder)) != name):
            status, reason = "conflict", f"Bu numara {name_of(holder)} adlı öğrencide kayıtlı."
        elif person and row["number"] and person.student_number and person.student_number != row["number"]:
            status, reason = "conflict", f"Bu öğrencinin kayıtlı numarası {person.student_number}."
        elif person and row["number"] and not person.student_number:
            status, reason = "number", "Zaten kayıtlı. Yalnız öğrenci numarası eklenecek."
        elif person:
            status, reason = "known", "Zaten kayıtlı." if person.is_active else "Zaten kayıtlı ama pasif. Listeden yeniden etkinleştirin."
        elif holder:
            status, reason = "known", f"Bu ad ve numarayla zaten kayıtlı. Kayıtlı e-postası: {holder.email}"
        elif same := by_name.get(name):
            status, reason = "similar", "Aynı adda kayıtlı öğrenci var: " + " · ".join(filter(None, (same.class_branch, same.email)))
        row.update(status=status, reason=reason, person=person.id if person else None)
        if status in ("new", "similar") and row["parent_email"] and (parent := by_email.get(row["parent_email"])):
            if parent.role != UserRole.VELI or parent.is_deleted:
                row.update(status="conflict", reason="Veli E-postası kurumda başka bir hesapta kullanılıyor.")
            elif name_key(name_of(parent)) != name_key(full_name(row["parent_first"], row["parent_last"])):
                row.update(status="conflict", reason=f"Veli E-postası {name_of(parent)} adlı velide kayıtlı.")
            elif not parent.is_active:
                row.update(status="conflict", reason="Velinin hesabı pasif.")
            else:
                row["parent_id"] = parent.id


async def read(db, user, filename, data):
    """The digest covers the file and the verdicts, so any change after the preview is noticed."""
    rows = await run_in_threadpool(parse_students, filename, data)
    people = (await db.execute(select(
        User.id, User.first_name, User.last_name, User.email, User.role, User.is_active, User.is_deleted,
        StudentProfile.class_branch, StudentProfile.student_number,
    ).outerjoin(StudentProfile, and_(StudentProfile.tenant_id == User.tenant_id, StudentProfile.user_id == User.id))
        .where(User.tenant_id == user.tenant_id).order_by(User.created_at, User.id))).all()
    match(rows, people)
    state = [[row["status"], row["reason"], str(row["parent_id"])] for row in rows]
    used = {fold(person.class_branch) for person in people if person.class_branch}
    grades = {row["grade"] for row in rows if row["status"] in ("new", "similar") and row["grade"] and fold(row["grade"]) not in used}
    return rows, sha256(data + json.dumps(state).encode()).hexdigest(), sorted(grades) if used else []


async def preview(db, user, filename, data):
    rows, digest, grades = await read(db, user, filename, data)
    return dict(digest=digest, new_grades=grades, rows=[dict(
        line=row["line"], status=row["status"], reason=row["reason"], number=row["number"][:20],
        name=full_name(row["first"], row["last"])[:200], email=row["email"][:320], grade=row["grade"][:20],
        parent=full_name(row["parent_first"], row["parent_last"])[:200], parent_email=row["parent_email"][:320],
        parent_known=row["parent_id"] is not None) for row in rows])


async def save(db, user, filename, data, approval):
    rows, digest, _ = await read(db, user, filename, data)
    if approval is None:
        # Older clients send the file alone. Nothing may be left out without being shown, so every row has to be new.
        refused = next((row for row in rows if row["status"] != "new"), None)
        if refused:
            raise HTTPException(422 if refused["status"] == "invalid" else 409,
                                f"{refused['line']}. satır: {refused['reason']} Hiçbir öğrenci eklenmedi.")
        if any(row["parent_email"] for row in rows):
            fail("Veli bilgisi olan dosyayı ön izleyerek yükleyin. Hiçbir öğrenci eklenmedi.")
    elif approval.digest != digest:
        raise HTTPException(409, "Dosya veya kayıtlar ön izlemeden sonra değişti. Dosyayı yeniden seçin.")
    elif not approval.include <= {row["line"] for row in rows if row["status"] == "similar"}:
        fail("Eklenecek satırları kontrol edin.")
    added = [row for row in rows if row["status"] == "new" or approval and row["line"] in approval.include]
    numbered = {row["person"]: row["number"] for row in rows if row["status"] == "number"}
    if not added and not numbered:
        fail("Dosyada eklenecek yeni öğrenci yok.")
    # Nobody knows this password. Everyone chooses their own with a sign-in code.
    secret = await run_in_threadpool(get_password_hash, token_urlsafe(32))

    def account(role, first, last, email, **more):
        person = User(id=uuid4(), tenant_id=user.tenant_id, first_name=first, last_name=last, email=email, role=role,
                      password_hash=secret, **more)
        db.add(person)
        return person

    try:
        links, parents, students = [], {}, []
        rooms = {fold(name): room for room, name in await db.execute(select(Classroom.id, Classroom.name).where(
            Classroom.tenant_id == user.tenant_id, Classroom.is_deleted.is_(False)))}
        for row in added:
            student = account(UserRole.OGRENCI, row["first"], row["last"], row["email"])
            student.student_profile = StudentProfile(tenant_id=user.tenant_id, class_branch=row["grade"] or None,
                                                     student_number=row["number"] or None,
                                                     classroom_id=rooms.get(fold(row["grade"])))
            students.append(student.id)
            if approval and approval.parents and (email := row["parent_email"]):
                if email not in parents:
                    parents[email] = row["parent_id"] or account(
                        UserRole.VELI, row["parent_first"], row["parent_last"], email, phone=row["parent_phone"] or None).id
                links.append((student.id, parents[email]))
        await db.flush()
        for student, parent in links:
            db.add(StudentParent(tenant_id=user.tenant_id, student_id=student, parent_id=parent, payer=approval.payers,
                                 verified_at=datetime.now(timezone.utc), verified_by=user.id))
            note(db, user, "parent_linked", parent, related=student, detail="guardian,payer" if approval.payers else "guardian")
        await add_numbers(db, user, numbered)
        await joined(db, user, *students)
        await db.commit()
    except IntegrityError as exc:
        if exc.orig.sqlstate == "23505":
            raise HTTPException(409, "Kayıtlar bu sırada değişti. Hiçbir öğrenci eklenmedi, dosyayı yeniden seçin.") from exc
        raise
    return dict(created=len(added))


async def add_numbers(db, user, numbered):
    profiles = {profile.user_id: profile for profile in await db.scalars(select(StudentProfile).where(
        StudentProfile.tenant_id == user.tenant_id, StudentProfile.user_id.in_(numbered)).with_for_update())}
    for student, number in numbered.items():
        profile = profiles.get(student)
        if profile is None:
            profile = StudentProfile(tenant_id=user.tenant_id, user_id=student)
            db.add(profile)
        elif profile.student_number:
            raise HTTPException(409, "Kayıtlar bu sırada değişti. Hiçbir öğrenci eklenmedi, dosyayı yeniden seçin.")
        profile.student_number = number
