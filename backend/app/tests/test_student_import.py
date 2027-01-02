"""A list of students from a spreadsheet: shown row by row first, then only what the manager approved is added."""
import json
from io import BytesIO

import pytest
from openpyxl import load_workbook
from sqlalchemy import text

from backend.app.services import student_import
from backend.app.tests.test_attendance_accounts import email_for
from backend.app.tests.test_calendar_portal import portal

pytestmark = pytest.mark.asyncio
SEND, LOOK = "/users/students/import", "/users/students/import/preview"
HEADER = "Öğrenci No;Ad;Soyad;E-posta;Sınıf;Veli Adı;Veli Soyadı;Veli E-postası;Veli Telefonu"


def sheet(*rows, header=HEADER):
    return {"file": ("liste.csv", "\n".join((header, *rows)).encode("utf-8-sig"))}


async def look(api, files):
    answer = await api.post(LOOK, files=files)
    assert answer.status_code == 200, answer.text
    return answer.json()


async def send(api, files, seen, **choice):
    return await api.post(SEND, files=files, data=dict(payload=json.dumps(dict(digest=seen["digest"], **choice))))


async def people(conn):
    return (await conn.execute(text("""SELECT u.role::text, u.first_name, u.email, p.student_number FROM users u
        LEFT JOIN student_profiles p ON p.user_id = u.id ORDER BY u.email"""))).all()


async def test_the_same_file_twice_adds_nobody(portal):
    api, _, _, conn = portal
    files = sheet("0042;Çağrı;Işık;Cagri.Isik@Example.com;11-B;;;;", "43;İnci;Öz;inci@example.com;11-B;;;;")
    before = await people(conn)
    seen = await look(api, files)
    assert [row["status"] for row in seen["rows"]] == ["new", "new"] and await people(conn) == before
    assert (await send(api, files, seen)).json() == {"created": 2}
    after = await people(conn)
    assert len(after) == len(before) + 2
    assert ("OGRENCI", "Çağrı", "cagri.isik@example.com", "0042") in [tuple(row) for row in after]

    # Every way of sending it again: the old preview, a new preview and the file alone.
    assert (await send(api, files, seen)).status_code == 409
    again = await look(api, files)
    assert [row["status"] for row in again["rows"]] == ["known", "known"]
    nothing = await send(api, files, again)
    assert nothing.status_code == 422 and "yeni öğrenci yok" in nothing.json()["detail"]
    alone = await api.post(SEND, files=files)
    assert alone.status_code == 409 and alone.json()["detail"].startswith("2. satır: Zaten kayıtlı.")
    # Written by another hand: capital letters, no number, another e-mail address.
    other = sheet(";ÇAĞRI;IŞIK;CAGRI.ISIK@EXAMPLE.COM;11-B;;;;", "43;INCI;ÖZ;baska@example.com;11-B;;;;")
    assert [row["status"] for row in (await look(api, other))["rows"]] == ["known", "known"]
    assert await people(conn) == after


async def test_every_row_is_set_apart_with_its_reason(portal):
    api, _, ids, conn = portal
    assert (await api.put(f"/users/{ids[6]}/student-number", json=dict(number="7"))).status_code == 204
    name = "Account;2 Test"
    rows = {
        "1;Ali;Bir;ali@example.com;12-A;;;;": ("new", None),
        "1;Veli;İki;iki@example.com;12-A;;;;": ("invalid", "Öğrenci No 2. satırdakiyle aynı."),
        "3;Can;Üç;ALI@example.com;12-A;;;;": ("invalid", "E-posta 2. satırdakiyle aynı."),
        "4;;Dört;dort@example.com;12-A;;;;": ("invalid", "Eksik bilgi: Ad."),
        "5;Ece;Beş;ece@;12-A;;;;": ("invalid", "E-posta geçersiz."),
        "6;=Efe;Altı;efe@example.com;12-A;;;;": ("invalid", "Ad geçersiz bir karakterle"),
        "6 a;Efe;Altı;efe@example.com;12-A;;;;": ("invalid", "Öğrenci No yalnız"),
        "8;Eda;Sekiz;eda@example.com;12.01.2027;;;;": ("invalid", "Sınıf bir tarihe dönüşmüş."),
        "9;Ela;Dokuz;ela@example.com;12-A;Anne;;;": ("invalid", "Veli için eksik bilgi: Veli Soyadı, Veli E-postası."),
        "10;Eli;On;eli@example.com;12-A;Anne;On;eli@example.com;": ("invalid", "Veli E-postası 11. satırdaki"),
        "11;Ali;Bir;ali2@example.com;12-A;;;;": ("similar", "2. satırda aynı adda"),
        "7;Oya;Yedi;oya@example.com;12-A;;;;": ("conflict", "Bu numara Account 6 Test"),
        f"12;Oya;Yedi;{email_for(ids[7])};12-A;;;;": ("conflict", "Bu e-posta Account 7 Test"),
        f"13;Oya;Yedi;{email_for(ids[0])};12-A;;;;": ("conflict", "başka bir hesapta"),
        f"8;Account;6 Test;{email_for(ids[6])};12-A;;;;": ("conflict", "kayıtlı numarası 7."),
        f"20;{name};{email_for(ids[2])};12-A;;;;": ("number", "Yalnız öğrenci numarası"),
        f"21;{name};yeni@example.com;12-A;;;;": ("similar", "Aynı adda kayıtlı öğrenci var"),
        "22;Su;Veli;su@example.com;12-A;Ad;Soyad;" + email_for(ids[4]) + ";": ("conflict", "Veli E-postası kurumda başka"),
        "23;Ada;Veli;ada@example.com;12-A;Ad;Soyad;" + email_for(ids[3]) + ";": ("conflict", "Veli E-postası Account 3 Test"),
        "24;Ege;Veli;ege@example.com;12-A;Ad;Soyad;anne@example.com;x": ("invalid", "Veli Telefonu geçersiz"),
        "25;Nil;Uzun;nil@example.com;12-A;;;;;fazla": ("invalid", "Başlıktan fazla sütun"),
    }
    files = sheet(*rows)
    seen = (await look(api, files))
    for row, (line, (status, reason)) in zip(seen["rows"], rows.items(), strict=True):
        assert row["status"] == status and (reason or "") in (row["reason"] or ""), (line, row)
    before = await people(conn)
    assert (await send(api, files, seen, include=[3])).status_code == 422  # Only a namesake can be allowed.
    assert (await api.post(SEND, files=files)).status_code == 422
    assert (await api.post(SEND, files=files, data=dict(payload='{"digest": 1, "x": 2}'))).status_code == 422
    assert await people(conn) == before
    assert (await send(api, files, seen, include=[12])).json() == {"created": 2}
    added = {(row.email, row.student_number) for row in await people(conn)} - {(row.email, row.student_number) for row in before}
    assert added == {("ali@example.com", "1"), ("ali2@example.com", "11"), (email_for(ids[2]), "20")}


@pytest.mark.parametrize("content, status, reason", [
    (b"", 422, "Ad, Soyad, E-posta"), (b"x", 422, "“x” başlığı tanınmadı"),
    ("Ad;Soyad;E-posta;Ad".encode(), 422, "iki kez"), ("Ad;Soyad".encode(), 422, "eksik: E-posta"),
    ("Ad;Soyad;E-posta;TC No\nA;B;a@example.com;1".encode(), 422, "“TC No” başlığı tanınmadı"),
    ("Ad;Soyad;E-posta\n;;".encode(), 422, "öğrenci satırı bulunamadı"), (b"Ad;Soyad\0", 415, "CSV"),
    (("Ad;Soyad;E-posta\n" + "A;B;a@example.com\n" * 501).encode(), 413, "en fazla 501 satır"),
])
async def test_an_unreadable_file_says_why(portal, content, status, reason):
    api, *_ = portal
    answer = await api.post(LOOK, files={"file": ("liste.csv", content)})
    assert answer.status_code == status and reason in answer.json()["detail"], answer.text


async def test_parents_come_only_with_the_managers_word(portal):
    api, login, ids, conn = portal
    known = email_for(ids[3])
    files = sheet("1;Ada;Demir;ada@example.com;10-A;Ayşe;Demir;ayse@example.com;0555 000 00 00",
                  "2;Arda;Demir;arda@example.com;10-B;Ayşe;Demir;AYSE@example.com;",
                  f"3;Naz;Test;naz@example.com;10-B;Account;3 Test;{known};")
    seen = await look(api, files)
    assert [(row["status"], row["parent"], row["parent_known"]) for row in seen["rows"]] == [
        ("new", "Ayşe Demir", False), ("new", "Ayşe Demir", False), ("new", "Account 3 Test", True)]
    alone = await api.post(SEND, files=files)
    assert alone.status_code == 422 and "ön izleyerek" in alone.json()["detail"]

    async def links():
        return sorted(map(tuple, (await conn.execute(text("""SELECT s.email, p.email, l.guardian, l.payer, l.verified_by::text
            FROM student_parents l JOIN users s ON s.id = l.student_id JOIN users p ON p.id = l.parent_id
            WHERE s.email LIKE '%@example.com' AND s.first_name IN ('Ada', 'Arda', 'Naz')"""))).all()))

    without = await conn.begin_nested()
    assert (await send(api, files, seen)).json() == {"created": 3}
    assert not await links() and not await conn.scalar(text("SELECT count(*) FROM users WHERE email = 'ayse@example.com'"))
    await without.rollback()
    assert (await send(api, files, seen, parents=True)).json() == {"created": 3}
    assert await links() == [("ada@example.com", "ayse@example.com", True, False, ids[1]),
                             ("arda@example.com", "ayse@example.com", True, False, ids[1]),
                             ("naz@example.com", known, True, False, ids[1])]
    assert await conn.scalar(text("SELECT count(*) FROM users WHERE email = 'ayse@example.com'")) == 1
    events = (await api.get("/users/security-events")).json()
    assert sum(event["title"] == "Veli öğrenciye bağlandı" for event in events) == 3
    await login(3)
    assert "Naz Test" in [child["name"] if "name" in child else f"{child['first_name']} {child['last_name']}"
                          for child in (await api.get("/parent/my-children")).json()]


async def test_new_accounts_start_with_a_sign_in_code(portal):
    api, _, _, conn = portal
    files = sheet("1;Ada;Demir;ada@example.com;10-A;;;;")
    assert (await send(api, files, await look(api, files))).status_code == 201
    student = str(await conn.scalar(text("SELECT id FROM users WHERE email = 'ada@example.com'")))
    code = (await api.post(f"/users/{student}/login-code")).json()["code"]
    checked = await api.post("/auth/password-reset/verify", json=dict(email="ada@example.com", code=code))
    done = await api.post("/auth/reset-password", json=dict(reset_token=checked.json()["reset_token"], password="Uzun-Parola-1"))
    assert done.status_code == 204, done.text
    assert (await api.post("/auth/login", json=dict(email="Ada@Example.com", password="Uzun-Parola-1"))).status_code == 200


async def test_a_number_belongs_to_one_student(portal):
    api, login, ids, conn = portal
    path = "/users/{}/student-number".format
    assert (await api.put(path(ids[2]), json=dict(number="A-7"))).status_code == 204
    taken = await api.put(path(ids[6]), json=dict(number="A-7"))
    assert taken.status_code == 409 and "başka bir öğrencide" in taken.json()["detail"]
    for wrong in (" ", "7 8", "-7", "=1", "x" * 21):
        assert (await api.put(path(ids[6]), json=dict(number=wrong))).status_code == 422, wrong
    assert (await api.get(f"/users/{ids[2]}/parents")).json()["student_number"] == "A-7"
    assert {row["id"]: row["student_number"] for row in (await api.get("/users/?role=OGRENCI")).json()}[ids[2]] == "A-7"
    new = dict(email="Yeni.Kisi@Example.com", password="Uzun-Parola-1", first_name="Yeni", last_name="Kişi", role="OGRENCI")
    assert (await api.post("/users/", json=dict(new, student_number="A-7"))).status_code == 409
    added = await api.post("/users/", json=dict(new, student_number="A-8"))
    assert added.status_code == 201 and added.json()["student_number"] == "A-8"
    assert (await api.post("/users/", json=dict(new, email="yeni.kisi@example.com"))).status_code == 400
    signed = await api.post("/auth/login", json=dict(email="Yeni.Kisi@Example.com", password="Uzun-Parola-1"))
    assert signed.status_code == 200  # Capital letters in the address used to lock the new student out.
    assert (await api.put(path(ids[0]), json=dict(number="9"))).status_code == 404  # A teacher.
    assert (await api.put(path(ids[2]), json=dict(number=None))).status_code == 204
    assert (await api.put(path(ids[6]), json=dict(number="A-7"))).status_code == 204

    files = sheet("A-7;Deniz;Örnek;deniz@example.com;9-A;;;;")
    await login(5)  # Another institution has its own numbers, and its lists never mention these people.
    assert (await api.put(path(ids[6]), json=dict(number="1"))).status_code == 404
    assert [row["status"] for row in (await look(api, files))["rows"]] == ["new"]
    for index in (0, 2, 3):
        await login(index)
        assert (await api.put(path(ids[2]), json=dict(number="1"))).status_code == 403
        assert (await api.post(LOOK, files=files)).status_code == 403
        assert (await api.post(SEND, files=files)).status_code == 403


async def test_a_new_class_name_is_pointed_out(portal):
    api, _, _, conn = portal
    first = sheet("1;Ada;Bir;a1@example.com;11-B;;;;")
    assert (await send(api, first, await look(api, first))).status_code == 201
    seen = await look(api, sheet("2;Ada;İki;a2@example.com;11-b;;;;", "3;Ada;Üç;a3@example.com;11B;;;;", ";;;bozuk;99;;;;"))
    assert seen["new_grades"] == ["11B"]


async def test_the_example_keeps_numbers_as_typed(portal):
    api, *_ = portal
    book = load_workbook(BytesIO((await api.get("/users/students/export?extension=xlsx&template=true")).content))
    assert [cell.value for cell in book.active[1]] == list(student_import.COLUMNS.values())
    assert {book.active.column_dimensions[name].number_format for name in "ADEI"} == {"@"}
    book.active.append(["Deniz", "Örnek", "deniz@example.com", 12, 42, "Su", "Örnek", "su@example.com", 5550000000])
    out = BytesIO()
    book.save(out)
    row, = (await look(api, {"file": ("liste.xlsx", out.getvalue())}))["rows"]
    assert (row["status"], row["grade"], row["number"], row["parent"]) == ("new", "12", "42", "Su Örnek")


async def test_a_full_list_is_quick(portal):
    from time import perf_counter
    api, _, _, conn = portal
    rows = [f"{n};Ad{n};Soyad{n};ogrenci{n}@example.com;9-A;Veli{n};Soyad{n};veli{n}@example.com;" for n in range(500)]
    files, started = sheet(*rows), perf_counter()
    assert (await send(api, files, await look(api, files), parents=True, payers=True)).json() == {"created": 500}
    assert perf_counter() - started < 10  # The browser stops waiting long after this.
    assert await conn.scalar(text("SELECT count(*) FROM student_parents WHERE payer AND verified_by IS NOT NULL")) >= 500
