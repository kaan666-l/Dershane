"""Bulk results are linked only on a single exact name. Personal exams stay with their student."""
import json
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import event, text

from backend.app.main import app
from backend.app.services.bulk_exams import bulk_template, lookalikes, match, parse_bulk
from backend.app.tests.test_attendance_accounts import scope
from backend.app.tests.test_calendar_portal import portal, reassign
from backend.app.tests.test_exam_files import EXAMS, HEADER, csv_file, pdf_with_table, xlsx_file

BULK = EXAMS + "/bulk"
MINE = "/my-exams"
COLUMNS = ["Öğrenci Adı Soyadı", *HEADER]


def person(first, last, number=None):
    return SimpleNamespace(id=uuid4(), first_name=first, last_name=last, class_branch=None, student_number=number)


def refused(name, data):
    with pytest.raises(HTTPException) as caught:
        parse_bulk(name, data)
    return caught.value.detail


@pytest.mark.parametrize("name,build", [("a.csv", csv_file), ("a.xlsx", xlsx_file)])
def test_rows_are_grouped_by_student(name, build):
    entries, title, day, *_ = parse_bulk(name, build(
        ["Sınav Adı:", "TYT 3"], ["Sınav Tarihi:", "05.01.2024"], COLUMNS,
        ["Ayşe Işık", "Türkçe", "Paragraf", 10, 7, 2, 70], ["Ali Can", "Türkçe", "Paragraf", 10, 5, 5, 50],
        ["AYŞE IŞIK", "Fizik", "Optik", 4, 2, 1, 50]))
    assert [(e["name"], len(e["topics"])) for e in entries] == [("Ayşe Işık", 2), ("Ali Can", 1)]
    assert title == "TYT 3" and day.isoformat() == "2024-01-05"


def test_unclear_bulk_rows_are_refused():
    row = ["Fizik", "Optik", 4, 2, 1, 50]
    assert "Öğrenci Adı Soyadı" in refused("a.csv", csv_file(HEADER, row))
    assert "3. satırda öğrenci adı eksik" in refused("a.csv", csv_file(COLUMNS, ["Ali Can", *row], ["", *row]))
    assert "tekrar" in refused("a.csv", csv_file(COLUMNS, ["Ali Can", *row], ["ALİ CAN", *row]))
    assert "tutmuyor" in refused("a.csv", csv_file(COLUMNS, ["Ali Can", "Fizik", "Optik", 4, 4, 1, ""]))
    assert "bulunamadı" in refused("a.csv", csv_file(COLUMNS))


@pytest.mark.parametrize("extension", ["csv", "xlsx"])
def test_bulk_template_is_valid(extension):
    entries, *_ = parse_bulk("ornek." + extension, bulk_template(extension).body)
    assert [(e["number"], len(e["topics"])) for e in entries] == [("101", 5), ("102", 5)]


def test_pdf_pages_belong_to_students():
    rows = [["Ders", "Konu", "SS", "D", "Y", "%"], ["Fizik", "Optik", 4, 2, 1, 50]]
    entries, *_ = parse_bulk("a.pdf", pdf_with_table(rows, ["Adi Soyadi: AYSE ISIK"], pages=2))
    assert [(e["name"], e["where"]) for e in entries] == [("AYSE ISIK", "1. sayfa"), ("AYSE ISIK", "2. sayfa")]
    # Aynı kişiye ait iki sonuç kendiliğinden bağlanmaz.
    assert {e["status"] for e in match(entries, [person("Ayşe", "Işık")])} == {"ambiguous"}
    assert "1. sayfa: öğrenci adı" in refused("a.pdf", pdf_with_table(rows))


def test_only_a_single_exact_name_is_matched():
    ayse, first, second = person("Ayşe", "Işık"), person("Ali", "Can"), person("ALİ", "CAN")
    entries = [dict(name=name) for name in ("IŞIK AYŞE", "Ali Can", "Ayşe Iş", "A*** I***")]
    result = match(entries, [ayse, first, second])
    assert [row["status"] for row in result] == ["matched", "ambiguous", "missing", "missing"]
    assert result[0]["candidates"][0]["id"] == ayse.id and len(result[1]["candidates"]) == 2


@pytest.mark.asyncio
async def test_bulk_save_is_all_or_nothing(portal):
    api, login, ids, conn = portal
    tenant = (await api.get("/users/me")).json()["tenant_id"]
    await scope(conn, tenant)
    await conn.execute(text("UPDATE users SET first_name='Account 6' WHERE id=:i"), {"i": ids[7]})
    for index in (6, 7):
        await conn.execute(text("INSERT INTO student_profiles (user_id, tenant_id, class_branch) VALUES (:u, :t, '10-A')"),
                           dict(u=ids[index], t=tenant))
    await scope(conn, None)

    def document(right=8):
        return csv_file(COLUMNS, *[[name, "Fizik", "Optik", 10, right, 0, ""] for name in ("ACCOUNT 2 TEST", "Account 6 Test", "Ali Can")])

    async def preview(data):
        return await api.post(BULK + "/preview", files={"file": ("a.csv", data)})

    async def save(data, digest, choices, title="TYT 1", day="2024-01-01"):
        payload = dict(title=title, exam_date=day, digest=digest,
                       choices=[dict(key=key, student_id=student) for key, student in enumerate(choices)])
        return await api.post(BULK, data={"payload": json.dumps(payload)}, files={"file": ("a.csv", data)})

    async def stored():
        return [len((await api.get(f"{EXAMS}/{ids[i]}")).json()) for i in (2, 6, 7)]

    await login(0)
    data = document()
    read = (await preview(data)).json()
    assert [e["status"] for e in read["entries"]] == ["matched", "ambiguous", "missing"]
    assert {c["id"] for c in read["entries"][1]["candidates"]} == {ids[6], ids[7]}
    digest = read["digest"]
    # Adı ve sınıfı aynı iki öğrenci ayırt edilemez, sonuç hiçbirine bağlanmaz.
    assert set(read["indistinct"]) == {ids[6], ids[7]}
    for choices in ([ids[2], ids[6], None], [ids[2], None, ids[7]]):
        refusal = await save(data, digest, choices)
        assert refusal.status_code == 422 and "aynı ad ve sınıfta" in refusal.json()["detail"]
    assert await stored() == [0, 0, 0]
    await scope(conn, tenant)
    await conn.execute(text("UPDATE student_profiles SET class_branch='10-B' WHERE user_id=:u"), {"u": ids[7]})
    await scope(conn, None)
    read = (await preview(data)).json()
    assert read["indistinct"] == [] and {c["class_branch"] for c in read["entries"][1]["candidates"]} == {"10-A", "10-B"}
    digest = read["digest"]
    for choices, code in (([ids[2], ids[6]], 422), ([ids[6], ids[7], None], 422), ([ids[2], ids[2], None], 422),
                          ([ids[2], ids[6], ids[2]], 422), ([None, None, None], 422), ([ids[2], ids[6], ids[5]], 409),
                          ([ids[2], ids[6], ids[0]], 409)):
        assert (await save(data, digest, choices)).status_code == code, choices
    assert (await save(document(7), digest, [ids[2], ids[6], None])).status_code == 409
    assert (await save(data, digest, [ids[2], ids[6], None], day="2999-01-01")).status_code == 422
    assert await stored() == [0, 0, 0]

    result = await save(data, digest, [ids[2], ids[6], None])
    assert result.status_code == 201 and result.json() == {"created": 2, "skipped": 1}
    assert await stored() == [1, 1, 0]
    # Bir öğrencide kayıt varsa diğerleri de kaydedilmez.
    repeated = await save(data, digest, [ids[2], ids[7], None])
    assert repeated.status_code == 409 and "Account 2 Test" in repeated.json()["detail"]
    assert await stored() == [1, 1, 0]

    # Mevcut risk hesabı toplu kayıtta da çalışır.
    for day, right in ((2, 8), (3, 3)):
        data = document(right)
        digest = (await preview(data)).json()["digest"]
        assert (await save(data, digest, [ids[2], None, None], day=f"2024-01-0{day}")).status_code == 201
    app.state.limiter.reset()
    await login(1)
    risk, = (await api.get("/api/v1/guidance/risks")).json()
    assert risk["student_id"] == ids[2]
    assert (await api.get(EXAMS + "/bulk-template?extension=xlsx")).status_code == 200

    await login(5)
    foreign = (await preview(data)).json()
    assert {e["status"] for e in foreign["entries"]} == {"missing"}
    assert (await save(data, foreign["digest"], [ids[2], None, None])).status_code == 409
    for index in (2, 3):
        await login(index)
        assert (await preview(data)).status_code == 403
        assert (await save(data, digest, [ids[2], None, None])).status_code == 403
        assert (await api.get(EXAMS + "/bulk-template?extension=csv")).status_code == 403


def test_lookalikes_need_the_same_name_and_class():
    people = [person("Ali", "Can"), person("ALİ", "CAN"), person("Ali", "Can"), person("Ayşe", "Işık")]
    for student, branch in zip(people, ("10-A", "10-a", "10-B", "10-A")):
        student.class_branch = branch
    assert lookalikes(people) == [people[0].id, people[1].id]


@pytest.mark.asyncio
async def test_bulk_risk_reads_do_not_grow_with_students(portal):
    api, login, ids, conn = portal
    await reassign(api, ids[4], "OGRENCI_KOCU")
    group = [ids[2], ids[6], ids[7]]

    async def save(day, right, choices):
        data = csv_file(COLUMNS, *[[f"Account {i} Test", "Fizik", "Optik", 10, right, 0, ""] for i in (2, 6, 7)])
        digest = (await api.post(BULK + "/preview", files={"file": ("a.csv", data)})).json()["digest"]
        payload = dict(title="TYT", exam_date=f"2024-01-0{day}", digest=digest,
                       choices=[dict(key=key, student_id=student) for key, student in enumerate(choices)])
        reads = []

        def record(connection, cursor, statement, *_):
            if statement.lstrip().upper().startswith(("SELECT", "WITH")):
                reads.append(statement)

        event.listen(conn.sync_connection, "before_cursor_execute", record)
        try:
            result = await api.post(BULK, data={"payload": json.dumps(payload)}, files={"file": ("a.csv", data)})
        finally:
            event.remove(conn.sync_connection, "before_cursor_execute", record)
        assert result.status_code == 201, result.text
        return len(reads)

    # Dördüncü en yeni sonuç (net 1) hesaba girmez.
    for day, right in ((1, 1), (2, 8), (3, 8)):
        await save(day, right, group)
    one = await save(4, 3, [ids[2], None, None])
    assert await save(4, 3, [None, ids[6], ids[7]]) == one
    risks = (await api.get("/api/v1/guidance/risks")).json()
    assert {r["student_id"] for r in risks} == set(group) and len(risks) == 3
    assert all(r["risk_level"] == "CRITICAL" and "%62.5" in r["reason"] for r in risks)
    app.state.limiter.reset()
    await login(4)
    assert [n["title"] for n in (await api.get("/notifications/")).json()] == ["Başarı düşüşü uyarısı"] * 3


@pytest.mark.asyncio
async def test_personal_exams_stay_with_their_student(portal):
    api, login, ids, conn = portal
    await login(2)
    document, other = (csv_file(COLUMNS, [name, "Fizik", "Optik", 10, 8, 0, 80]) for name in ("ACCOUNT 2 TEST", "Account 6 Test"))

    async def preview(data):
        return await api.post(MINE + "/preview", files={"file": ("a.csv", data)})

    read = await preview(document)
    assert read.status_code == 200 and read.json()["name_checked"]
    assert (await preview(other)).status_code == 422
    assert (await api.get(MINE + "/")).json() == []
    payload = dict(title="Evde TYT", exam_date="2024-01-01", topics=read.json()["topics"])
    assert (await api.post(MINE + "/", json=dict(payload, student_id=ids[6]))).status_code == 422
    for day, right in ((1, 8), (2, 8), (3, 2)):
        payload.update(exam_date=f"2024-01-0{day}", topics=[dict(topic="Fizik · Optik", correct=right, wrong=0, blank=10 - right)])
        saved = await api.post(MINE + "/", json=payload)
        assert saved.status_code == 201 and saved.json()["student_id"] == ids[2] and saved.json()["net"] == right
    assert (await api.post(MINE + "/", json=payload)).status_code == 409
    # Yeni oturumda da durur, kurum sonuçlarına ve riske karışmaz.
    await login(2)
    assert len((await api.get(MINE + "/")).json()) == 3
    assert (await api.get(f"{EXAMS}/{ids[2]}")).json() == []
    assert (await api.get(MINE + "/template?extension=csv")).status_code == 200
    await login(6)
    assert (await api.get(MINE + "/")).json() == []
    for index in (0, 1, 3):
        await login(index)
        assert (await api.get(MINE + "/")).status_code == 403
        assert (await api.post(MINE + "/", json=payload)).status_code == 403
        assert (await preview(document)).status_code == 403
    await login(1)
    assert (await api.get("/api/v1/guidance/risks")).json() == []
    assert (await api.get(f"{EXAMS}/{ids[2]}")).json() == []
