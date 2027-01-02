"""One exam, many students. The file is read again on saving, and nothing is stored unless every choice is valid."""
import json
import re
from collections import Counter
from hashlib import sha256

from fastapi import HTTPException
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from ..guidance.models import PracticeExam
from ..guidance.services import GuidanceService
from ..models import StudentProfile, User, UserRole
from ..schemas.institution import Rules, preferences
from .exam_files import (
    MAX_TOPICS, TEMPLATE_HEADER, TEMPLATE_ROWS, TOTALS, fail, file_kind, find_columns, fold, pdf_pages, preface_text,
    read_details, read_tables, read_topic, section_total, sheet_download, text_rows,
)
from . import exam_uploads
from .exam_layouts import keep, known, rewritten, saved
from .names import full_name
from .staff_scope import limit, students_of
from .study_assignment import active_users, students

MAX_BULK_ROWS = 5000
MAX_BULK_PAGES = 40
MAX_PEOPLE = 200
NUMBER = re.compile(r"(?:Öğrenci|Okul)\s+(?:No|Numaras[ıi])\s*:\s*([0-9]{1,10})\b", re.I)


def bulk_template(extension):
    people = (("Örnek Öğrenci Bir", 101), ("Örnek Öğrenci İki", 102))
    rows = [(*person, *row, round(100 * row[3] / row[2])) for person in people for row in TEMPLATE_ROWS]
    return sheet_download([("Öğrenci Adı Soyadı", "Öğrenci No", *TEMPLATE_HEADER), *rows], "ornek-toplu-deneme", extension)


def sheet_entries(rows, lines=None, apart=False):
    """Group result rows by student. Every row must name its student, a name is never carried down.

    `lines` are the rows of the uploaded file when its columns were rewritten. `apart` means that each of them is another
    student, so two people with the same name stay two results.
    """
    start = next((i for i, row in enumerate(rows) if find_columns(row)), None)
    columns = find_columns(rows[start]) if start is not None else None
    if not columns or "student" not in columns:
        fail("Toplu belgede Öğrenci Adı Soyadı, Ders, Konu Adı, Doğru ve Yanlış ile Soru Sayısı veya Boş sütunları olmalı. "
             "Dosyanızın düzeni farklıysa sütunları bir kez eşleştirin.")
    width, groups = len(rows[start]), {}
    for index, cells in enumerate(rows[start + 1:], start=start + 1):
        if not any(cells) or cells == rows[start]:
            continue
        line = lines[index] if lines else index + 1
        where = f"{line}. satırda"
        if any(cells[width:]):
            fail(f"{where} başlıktan fazla sütun var.")
        row = {key: cells[place] if place < len(cells) else "" for key, place in columns.items()}
        if any(fold(value) in TOTALS for value in (cells[0], row["lesson"], row["topic"])) or section_total(row["topic"]):
            continue
        if not row["student"]:
            fail(f"{where} öğrenci adı eksik. Adı her satıra yazın, birleştirilmiş hücre kullanmayın.")
        if len(row["student"]) > 200 or not row["student"].isprintable():
            fail(f"{where} öğrenci adı geçersiz.")
        number = row.get("number", "")
        entry = groups.setdefault((fold(row["student"]), number, apart and line), dict(
            name=row["student"], number=number or None, where=f"{line}. satır", topics=[], seen=set()))
        topic = read_topic(row, where, row["lesson"])
        if fold(topic["topic"]) in entry["seen"]:
            fail(f"{where} {row['student']} için aynı ders ve konu tekrar ediyor: {topic['topic']}")
        entry["seen"].add(fold(topic["topic"]))
        entry["topics"].append(topic)
        if len(entry["topics"]) > MAX_TOPICS:
            fail(f"{where} {row['student']} için {MAX_TOPICS} konudan fazlası var.")
    for entry in groups.values():
        del entry["seen"]
    _, title, exam_date = read_details(preface_text(rows[:start]), {})
    return list(groups.values()), title, exam_date


def pdf_entries(data):
    """Each page is one student's own report."""
    entries, titles, dates = [], {}, set()
    for page, (tables, text) in enumerate(pdf_pages(data, MAX_BULK_PAGES), start=1):
        if not tables and not text.strip():
            continue
        try:
            topics, names, _, _ = read_tables(tables, merged=True)
            if not topics:
                fail("sonuç tablosu bulunamadı.")
            student, title, exam_date = read_details(text, names)
            if not student:
                fail("öğrenci adı bulunamadı. Sayfada “Adı Soyadı: …” yazmalı.")
        except HTTPException as exc:
            raise HTTPException(exc.status_code, f"{page}. sayfa: {exc.detail}") from exc
        number = NUMBER.search(text)
        entries.append(dict(name=student[:200], number=number and number[1], where=f"{page}. sayfa", topics=topics))
        if title:
            titles[fold(title)] = title
        if exam_date:
            dates.add(exam_date)
    if len(titles) > 1 or len(dates) > 1:
        fail("Sayfalarda farklı deneme adları veya tarihleri var. Her denemeyi ayrı dosyada yükleyin.")
    return entries, next(iter(titles.values()), None), next(iter(dates), None)


def sheet(filename, data):
    """The rows of a file whose columns can be explained."""
    kind = file_kind(filename, data)
    if kind == "pdf":
        fail("Sütunlar yalnız Excel ve CSV dosyalarında eşleştirilir.", 415)
    try:
        return text_rows(kind, data, MAX_BULK_ROWS)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(400, "Dosya okunamadı. Dosyanın bozuk olmadığını kontrol edin.") from exc


def tried(filename, data, plan):
    """The rows of the file, after every result in it was read with this plan."""
    rows = sheet(filename, data)
    if plan.line >= len(rows):
        fail("Başlık satırını yeniden seçin.")
    written, lines, *_ = rewritten(rows, plan)
    if not sheet_entries(written, lines, bool(plan.lessons))[0]:
        fail("Seçtiğiniz sütunlarla hiçbir sonuç okunamadı. Başlık satırını ve sütunları kontrol edin.")
    return rows


def parse_bulk(filename, data, layouts=None):
    """(results, exam name, exam date, saved layout of the file, rows without a result, nets written in the file)"""
    kind, layout, empty, nets = file_kind(filename, data), None, [], []
    try:
        if kind == "pdf":
            entries, title, exam_date = pdf_entries(data)
        else:
            rows, lines = text_rows(kind, data, MAX_BULK_ROWS), None
            layout, plan = known(rows, layouts or {})
            if layout:
                rows, lines, empty, nets = rewritten(rows, plan)
            entries, title, exam_date = sheet_entries(rows, lines, bool(layout and plan.lessons))
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(400, "Dosya okunamadı. Örnek toplu belgenin biçimini kullanın.") from exc
    if not entries:
        fail("Belgede öğrenci sonucu bulunamadı.")
    if len(entries) > MAX_PEOPLE:
        fail(f"Bir seferde en fazla {MAX_PEOPLE} öğrenci yükleyin.", 413)
    return entries, title, exam_date, layout, empty, nets


def name_key(name):
    return tuple(sorted(fold(name).split()))


def school_number(written):
    """The number the institution gave. An identity number has eleven digits and is never compared. Excel drops leading zeros."""
    number = (written or "").strip().casefold()
    return None if not number or re.fullmatch("[0-9]{11}", number) else number.lstrip("0") or "0"


def fits(written, name):
    """Whether a name, of which the document may hide some letters, can be this person's."""
    if "*" not in written:
        return name_key(written) == name_key(name)
    parts, words = fold(written).split(), fold(name).split()
    shown = [part.partition("*")[0] for part in parts]
    return len(parts) == len(words) and all(shown) and all(map(str.startswith, words, shown))


def lookalikes(roster):
    """Students who share name, class and number. The screen has nothing else to tell them apart by."""
    groups = {}
    for student in roster:
        label = name_key(full_name(student.first_name, student.last_name)), fold(student.class_branch or ""), student.student_number
        groups.setdefault(label, []).append(student.id)
    return [student for group in groups.values() if len(group) > 1 for student in group]


def match(entries, roster, numbers=True):
    """Link a result to the student with the same number and name, or without a number to the only one with that name.

    When number and name point at different people, nobody is proposed. Namesakes, hidden names and two results for one
    student are left to the user as well. Without `numbers` the document has numbers of its own, which say nothing here.
    """
    named, numbered = {}, {}
    for student in roster:
        name = full_name(student.first_name, student.last_name)
        person = dict(id=student.id, name=name, class_branch=student.class_branch, number=student.student_number)
        named.setdefault(name_key(name), []).append(person)
        if number := school_number(student.student_number):
            numbered.setdefault(number, []).append(person)
    written = [(name_key(entry["name"]), school_number(entry.get("number")) if numbers else None) for entry in entries]
    names, given, result = Counter(name for name, _ in written), Counter(number for _, number in written), []
    for index, (entry, (name, number)) in enumerate(zip(entries, written)):
        same, owners = named.get(name, []), numbered.get(number, []) if number else []
        if owners:
            right = [row for row in owners if fits(entry["name"], row["name"])]
            status = "conflict" if not right else "matched" if len(right) == given[number] == 1 else "ambiguous"
            candidates = right or [*owners, *(row for row in same if row not in owners)]
        else:
            other = number and any(school_number(row["number"]) for row in same)  # Registered here under another number.
            status = "missing" if not same else "conflict" if other else "matched" if len(same) == names[name] == 1 else "ambiguous"
            candidates = same
        result.append(dict(entry, key=index, status=status, candidates=candidates))
    return result


def hide(entries, indistinct, allowed):
    """Names are matched against the whole institution, so a namesake elsewhere still makes a result ambiguous.

    Only the actor's own students are named in the answer.
    """
    for entry in entries:
        shown = [candidate for candidate in entry["candidates"] if candidate["id"] in allowed]
        entry.update(candidates=shown, status=entry["status"] if shown else "missing")
    return [student for student in indistinct if student in allowed]


def net_check(nets, divisor):
    """`nets` are (place in the file, right, wrong, written net). A publisher may round to one digit."""
    def wrong(rule):
        return [(where, right - miss / rule, written) for where, right, miss, written in nets if abs(right - miss / rule - written) > 0.051]

    def said(net):
        return f"{net:.2f}".rstrip("0").rstrip(".").replace(".", ",")

    different = wrong(divisor)
    other = next((rule for rule in (3, 4) if different and rule != divisor and not wrong(rule)), None)
    return dict(checked=len(nets), divisor=other, differences=[
        f"{where}: dosyada {said(written)}, hesaplanan {said(net)}" for where, net, written in different])


async def explain(db, actor, filename, data, form):
    """Save the columns of this file, but only when all of it can be read with them."""
    rows = await run_in_threadpool(tried, filename, data, form.plan)
    result = await keep(db, actor, rows, form)
    await db.commit()
    return result


async def read(db, actor, filename, data, numbers=True):
    """Parse and match. The digest covers the file and the matches, so any change after the preview is noticed."""
    tenant = actor.tenant_id
    entries, title, exam_date, layout, empty, nets = await run_in_threadpool(parse_bulk, filename, data, await saved(db, tenant))
    roster = (await db.execute(students(tenant).add_columns(StudentProfile.student_number).order_by(User.first_name, User.last_name, User.id))).all()
    entries, indistinct = match(entries, roster, numbers), lookalikes(roster)
    if actor.role != UserRole.MUDUR:
        indistinct = hide(entries, indistinct, set(await db.scalars(students_of(actor))))
    state = [[entry["status"], sorted(str(c["id"]) for c in entry["candidates"])] for entry in entries]
    digest = sha256(data + json.dumps([state, layout and layout.plan, numbers]).encode()).hexdigest()
    rules = Rules(**(await preferences(db, tenant)).get("rules", {}))
    return dict(title=title, exam_date=exam_date, divisor=rules.divisor, digest=digest, entries=entries,
                indistinct=indistinct, layout=layout and layout.name, empty=empty, numbers=numbers, nets=net_check(nets, rules.divisor)), rules


def chosen(entries, choices, indistinct):
    """Return {student id: entry} after checking every decision against the freshly read file."""
    decisions = {choice.key: choice.student_id for choice in choices}
    if len(decisions) != len(choices) or decisions.keys() != {entry["key"] for entry in entries}:
        fail("Her sonuç için öğrenci seçin veya sonucu atlayın.")
    result = {}
    for entry in entries:
        student = decisions[entry["key"]]
        if student is None:
            continue
        if entry["candidates"] and student not in {candidate["id"] for candidate in entry["candidates"]}:
            fail(f"{entry['name']} sonucu başka bir öğrenciye bağlanamaz.")
        if student in indistinct:
            fail(f"{entry['name']} sonucu için seçilen öğrenciyle aynı ad ve sınıfta başka bir öğrenci var. "
                 "Hangisi olduğu ayırt edilemediği için bu sonucu atlayın.")
        if student in result:
            fail(f"{result[student]['name']} ve {entry['name']} sonuçları aynı öğrenciye bağlanmış. Birini atlayın.")
        result[student] = entry
    if not result:
        fail("Kaydedilecek sonuç yok. En az bir öğrenci seçin.")
    return result


async def save(db, actor, filename, data, form):
    tenant = actor.tenant_id
    preview, rules = await read(db, actor, filename, data, form.numbers)
    if preview["digest"] != form.digest:
        raise HTTPException(409, "Dosya veya öğrenci listesi önizlemeden sonra değişti. Belgeyi yeniden okutun.")
    results = chosen(preview["entries"], form.choices, set(preview["indistinct"]))
    before = set() if form.corrects is None else await exam_uploads.remove(db, actor, form.corrects, "Yerine düzeltilmiş dosya yüklendi.", results)
    # Tek öğrenci kaydı da aynı satırı kilitler. Sabit sıra iki toplu kaydın birbirini kilitlemesini önler.
    locked = (await db.execute(limit(select(User.id, User.first_name, User.last_name).where(
        *active_users(tenant, UserRole.OGRENCI), User.id.in_(results)), actor, User.id).order_by(User.id).with_for_update())).all()
    if len(locked) != len(results):
        raise HTTPException(409, "Seçilen öğrencilerden biri artık listenizde değil. Belgeyi yeniden okutun.")
    stored = set(await db.scalars(select(PracticeExam.student_id).where(
        PracticeExam.tenant_id == tenant, PracticeExam.student_id.in_(results),
        PracticeExam.exam_date == form.exam_date, PracticeExam.title == form.title)))
    if stored:
        names = [full_name(row.first_name, row.last_name) for row in locked if row.id in stored]
        more = f" ve {len(names) - 5} öğrenci daha" if len(names) > 5 else ""
        raise HTTPException(409, f"Bu deneme daha önce kaydedilmiş: {', '.join(names[:5])}{more}. "
                                 "Bu öğrencileri atlayın. Hiçbir sonuç kaydedilmedi.")
    try:
        upload = await exam_uploads.add(db, actor, form, len(results), filename or "Adsız dosya", form.corrects)
        db.add_all(PracticeExam(tenant_id=tenant, student_id=student, title=form.title, exam_date=form.exam_date, upload_id=upload,
                                divisor=rules.divisor, topics=entry["topics"]) for student, entry in results.items())
        await db.flush()
    except IntegrityError as exc:
        raise HTTPException(409, "Sonuçlar kaydedilemedi. Belgeyi yeniden okutun.") from exc
    await GuidanceService.analyze_students(db, tenant, before | results.keys(), rules)
    await db.commit()
    return dict(created=len(results), skipped=len(preview["entries"]) - len(results))
