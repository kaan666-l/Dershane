"""Result lists with other columns are explained once. A student number goes before the name, and doubt stays with the user."""
import json

import pytest
from fastapi import HTTPException
from sqlalchemy import text

from backend.app.main import app
from backend.app.schemas.exam_layout import Plan
from backend.app.services.bulk_exams import fits, match, parse_bulk, school_number, tried
from backend.app.services.exam_layouts import best_guess, digest, rewritten, titles
from backend.app.tests.test_attendance_accounts import scope
from backend.app.tests.test_bulk_personal_exams import BULK, person, refused
from backend.app.tests.test_calendar_portal import portal
from backend.app.tests.test_exam_files import EXAMS, csv_file, xlsx_file

LAYOUTS = EXAMS + "/layouts"
# A publisher's list: merged lesson names, one student in each row, the net beside every lesson.
UPPER = ["", "", "TYT Türkçe (40)", "", "", "", "Matematik", "", "", ""]
LOWER = ["No", "Adı Soyadı", "D", "Y", "B", "N", "D", "Y", "B", "N"]


def wide(*people, extra=()):
    return [["YAYIN A TYT 3"], ["Sınav Tarihi:", "05.01.2024"], UPPER, LOWER, *map(list, people), *extra]


def plan(**changes):
    lessons = [dict(name="Türkçe", correct=2, wrong=3, blank=4), dict(name="Matematik", correct=6, wrong=7, blank=8)]
    return dict(dict(line=3, above=True, student=1, number=0, lessons=lessons), **changes)


class Layout:
    name = "Yayın A"

    def __init__(self, rows, **values):
        self.plan = Plan(**values).model_dump()
        self.header = digest(titles(rows, values["line"], values.get("above", False)), values.get("above", False))


def text_rows(rows):
    return [[str(cell) for cell in row] for row in rows]


def test_lessons_side_by_side_are_read_with_a_saved_layout():
    rows = wide([12, "Ayşe Işık", 30, 8, 2, 28, 20, 0, 20, 20], [7, "Ali Can", 10, 4, 26, 9, "", "", "", ""],
                [9, "Gelmeyen Kişi", 0, 0, 0, 0, "-", "-", "-", "-"], extra=[["", "Genel Ortalama", 20, 6, 14, 18, 20, 0, 20, 20]])
    layout = Layout(text_rows(rows), **plan())
    layouts = {layout.header: layout}
    for name, build in (("a.csv", csv_file), ("a.xlsx", xlsx_file)):
        assert "eşleştirin" in refused(name, build(*rows))
        entries, _, day, used, empty, _ = parse_bulk(name, build(*rows), layouts)
        assert used is layout and day.isoformat() == "2024-01-05" and empty == ["7. satır · Gelmeyen Kişi"]
        first, second = entries
        assert (first["name"], first["number"], first["where"]) == ("Ayşe Işık", "12", "5. satır")
        assert first["topics"] == [dict(topic="Türkçe · Dersin tamamı", correct=30, wrong=8, blank=2),
                                   dict(topic="Matematik · Dersin tamamı", correct=20, wrong=0, blank=20)]
        # Çözülmeyen ders sıfır sayılmaz, hiç yazılmaz.
        assert [topic["topic"] for topic in second["topics"]] == ["Türkçe · Dersin tamamı"]
    # Başlık başka satıra kaysa da düzen bulunur, sütun adı değişirse kullanılmaz.
    assert parse_bulk("a.csv", csv_file(["Sayfa 1"], *rows), layouts)[0][0]["where"] == "6. satır"
    # Numarasız listede iki adaş iki ayrı sonuçtur, dosya reddedilmez ve hiçbiri kendiliğinden bağlanmaz.
    twins = wide(["", "Ali Can", 10, 4, 26, 9, 1, 0, 39, 1], ["", "Ali Can", 20, 0, 20, 20, 2, 0, 38, 2])
    entries, *_ = parse_bulk("a.csv", csv_file(*twins), layouts)
    assert [row["topics"][0]["correct"] for row in entries] == [10, 20]
    assert {row["status"] for row in match(entries, [person("Ali", "Can")])} == {"ambiguous"}
    other = [*rows[:3], [*LOWER[:-1], "Puan"], *rows[4:]]
    with pytest.raises(HTTPException):
        parse_bulk("a.csv", csv_file(*other), layouts)


def test_titles_are_guessed_and_the_file_proves_the_plan():
    rows = wide([12, "Ayşe Işık", 30, 8, 2, 28, 20, 0, 20, 20])
    found = best_guess(text_rows(rows))
    assert (found["line"], found["above"], found["student"], found["number"]) == (3, True, 1, 0)
    assert found["lessons"] == [dict(name="TYT Türkçe", correct=2, wrong=3, blank=4, net=5), dict(name="Matematik", correct=6, wrong=7, blank=8, net=9)]
    assert len(tried("a.csv", csv_file(*rows), Plan(**plan()))) == 5
    for changes, said in ((dict(line=20), "Başlık satırını"), (dict(student=5), "tutmuyor"), (dict(lessons=[dict(name="Türkçe", correct=5, wrong=3, blank=40)]), "eksik")):
        if "student" in changes:
            changes = dict(lessons=[dict(name="Türkçe", correct=2, wrong=3, questions=20)])
        with pytest.raises(HTTPException) as caught:
            tried("a.csv", csv_file(*rows), Plan(**plan(**changes)))
        assert said in caught.value.detail
    with pytest.raises(HTTPException) as caught:
        tried("a.pdf", b"%PDF-1.4", Plan(**plan()))
    assert caught.value.status_code == 415


def test_rows_of_topics_keep_their_line_and_question_count():
    rows = text_rows([["Aday", "Bölüm", "Kazanım adı", "Doğru S.", "Yanlış S.", "Toplam S."], ["Ali Can", "Fizik", "Optik", 2, 1, 4]])
    explained = Plan(line=0, student=0, lesson=1, topic=2, correct=3, wrong=4, total=5)
    written, lines, empty, nets = rewritten(rows, explained)
    assert lines == [1, 2] and not empty and not nets and written[1] == ["Ali Can", "", "Fizik", "Optik", "2", "1", "4"]
    layout = Layout(rows, **explained.model_dump())
    entries, *_ = parse_bulk("a.csv", csv_file(*rows), {layout.header: layout})
    assert entries[0]["topics"] == [dict(topic="Fizik · Optik", correct=2, wrong=1, blank=1)]


def test_the_number_goes_before_the_name():
    first, second, ayse = person("Ali", "Can", "012"), person("Ali", "Can", "13"), person("Ayşe", "Işık", "A-7")
    roster = [first, second, ayse]

    def status(*entries, numbers=True):
        return [(row["status"], [candidate["id"] for candidate in row["candidates"]])
                for row in match([dict(name=name, number=number) for name, number in entries], roster, numbers)]

    # Adaşlar numarayla ayrılır. Excel'in sildiği baştaki sıfır aranmaz.
    assert status(("Ali Can", "12"), ("ALİ CAN", "13"), ("Işık Ayşe", "a-7")) == [
        ("matched", [first.id]), ("matched", [second.id]), ("matched", [ayse.id])]
    assert status(("Ali Can", None)) == [("ambiguous", [first.id, second.id])]
    # Numara birini, ad başkasını gösterirse kimse seçilmez, ikisi de gösterilir.
    assert status(("Ayşe Işık", "13")) == [("conflict", [second.id, ayse.id])]
    assert status(("Ayşe Işık", "99")) == [("conflict", [ayse.id])]
    assert status(("Ali Can", "13"), ("Ali  Can", "013")) == [("ambiguous", [second.id])] * 2
    assert status(("Veli Kaya", "99")) == [("missing", [])]
    # Kimlik numarası hiç karşılaştırılmaz. Belgenin kendi numaraları da kullanıcı söyleyince bırakılır.
    assert status(("Ayşe Işık", "12345678901")) == [("matched", [ayse.id])]
    assert status(("Ayşe Işık", "99"), ("Ali Can", "12"), numbers=False) == [("matched", [ayse.id]), ("ambiguous", [first.id, second.id])]
    # Yıldızlı ad yalnız numarayla ve görünen harfler tutarsa bağlanır.
    assert status(("Ay** I***", "A-7"), ("A*** C***", "A-7")) == [("ambiguous", [ayse.id]), ("conflict", [ayse.id])]
    assert status(("Ay** I***", "A-7")) == [("matched", [ayse.id])] and status(("Ay** I***", None)) == [("missing", [])]
    assert not fits("*** ***", "Ayşe Işık") and school_number("000") == "0" and school_number(" ") is None


@pytest.mark.parametrize("changes", [
    dict(line=0), dict(lessons=[]), dict(student=2), dict(topic=9), dict(lessons=[dict(name="Türkçe", correct=2, wrong=3)]),
    dict(lessons=[dict(name="Fen", correct=2, wrong=3, blank=4), dict(name="FEN", correct=5, wrong=6, blank=7)]),
    dict(student=None), dict(number=500), dict(extra=1)])
def test_an_incomplete_plan_is_refused(changes):
    with pytest.raises(ValueError):
        Plan(**plan(**changes))


@pytest.mark.asyncio
async def test_a_layout_is_saved_used_and_removed(portal):
    api, login, ids, conn = portal
    tenant = (await api.get("/users/me")).json()["tenant_id"]
    await scope(conn, tenant)
    await conn.execute(text("UPDATE users SET first_name='Account 6' WHERE id=:i"), {"i": ids[7]})
    for index, number in ((2, "102"), (6, "106"), (7, "107")):
        await conn.execute(text("INSERT INTO student_profiles (user_id, tenant_id, class_branch, student_number) VALUES (:u, :t, '10-A', :n)"),
                           dict(u=ids[index], t=tenant, n=number))
    await scope(conn, None)

    def document(right=30):
        return csv_file(*wide([102, "Account 2 Test", right, 0, 40 - right, right, 20, 0, 20, 20], [107, "Account 6 Test", 10, 0, 30, 10, 5, 0, 35, 5],
                              [106, "Account 2 Test", 1, 0, 39, 1, 1, 0, 39, 1]))

    async def send(path, data=None, **form):
        app.state.limiter.reset()
        return await api.post(path, data=form, files={"file": ("a.csv", data or document())})

    def explained(name="Yayın A", **changes):
        return json.dumps(dict(name=name, plan=plan(**changes)))

    await login(0)
    unknown = await send(BULK + "/preview")
    assert unknown.status_code == 422 and "eşleştirin" in unknown.json()["detail"]
    found = (await send(BULK + "/columns")).json()
    assert found["name"] is None and found["guess"]["line"] == 3 and len(found["guess"]["lessons"]) == 2
    assert found["titles"][2] == "TYT Türkçe (40) D" and found["rows"][4][1] == "Account 2 Test"
    moved = (await send(BULK + "/columns", line=2)).json()
    assert moved["guess"]["line"] == 2 and not moved["guess"]["lessons"]
    assert (await send(BULK + "/columns", line=25)).status_code == 422
    assert (await send(LAYOUTS, payload=explained(line=0))).json()["detail"] == "Ders adları başlık satırının üstünde olmalı."
    wrong = await send(LAYOUTS, payload=explained(lessons=[dict(name="Türkçe", correct=5, wrong=3, questions=20)]))
    assert wrong.status_code == 422 and "5. satırda" in wrong.json()["detail"]
    assert (await api.get(LAYOUTS)).json() == []
    kept = await send(LAYOUTS, payload=explained())
    assert kept.status_code == 201 and (kept.json()["name"], kept.json()["lessons"], kept.json()["removable"]) == ("Yayın A", 2, True)

    read = (await send(BULK + "/preview")).json()
    assert read["layout"] == "Yayın A" and read["numbers"] and read["exam_date"] == "2024-01-05"
    # Adaşlar numarayla ayrıldı. Başkasının numarasıyla gelen ad askıda kaldı.
    assert [(row["status"], {candidate["id"] for candidate in row["candidates"]}) for row in read["entries"]] == [
        ("matched", {ids[2]}), ("matched", {ids[7]}), ("conflict", {ids[2], ids[6]})]
    assert read["indistinct"] == [] and {row["number"] for row in read["entries"][2]["candidates"]} == {"102", "106"}
    plain = (await send(BULK + "/preview", numbers="false")).json()
    assert [row["status"] for row in plain["entries"]] == ["ambiguous"] * 3

    def form(preview, *students, **changes):
        return json.dumps(dict(title="TYT 3", exam_date="2024-01-05", digest=preview["digest"], numbers=preview["numbers"],
                               choices=[dict(key=key, student_id=student) for key, student in enumerate(students)]) | changes)

    assert (await send(BULK, payload=form(read, ids[2], ids[7], None, numbers=False))).status_code == 409
    assert (await send(BULK, payload=form(read, ids[6], ids[7], None))).status_code == 422
    # Düzen önizlemeden sonra değişirse eski önizleme kaydedilemez. Aynı başlık ikinci düzen açmaz.
    again = await send(LAYOUTS, payload=explained("Yayın A yeni", lessons=[dict(name="Türkçe", correct=2, wrong=3, blank=4)]))
    assert again.status_code == 201 and again.json()["id"] == kept.json()["id"]
    assert (await send(BULK, payload=form(read, ids[2], ids[7], None))).status_code == 409
    assert (await send(LAYOUTS, payload=explained())).status_code == 201
    saved = await send(BULK, payload=form(read, ids[2], ids[7], None))
    assert saved.status_code == 201 and saved.json() == dict(created=2, skipped=1)
    stored, = (await api.get(f"{EXAMS}/{ids[2]}")).json()
    assert stored["net"] == 50 and [topic["topic"] for topic in stored["topics"]] == ["Türkçe · Dersin tamamı", "Matematik · Dersin tamamı"]
    assert (await api.get(f"{EXAMS}/{ids[6]}")).json() == []

    # Başka personel kullanır ama silemez. Öğrenci, veli ve diğer kurum hiç göremez.
    key = LAYOUTS + "/" + kept.json()["id"]
    await login(1)
    assert (await api.get(LAYOUTS)).json()[0]["removable"] and (await send(LAYOUTS, payload=explained("Müdürün düzeni"))).status_code == 201
    await login(0)
    row, = (await api.get(LAYOUTS)).json()
    assert row["name"] == "Müdürün düzeni" and not row["removable"]
    assert (await api.delete(key)).status_code == 403
    await login(5)
    assert (await api.get(LAYOUTS)).json() == [] and (await api.delete(key)).status_code == 404
    assert (await send(BULK + "/preview")).status_code == 422
    for index in (2, 3):
        await login(index)
        assert (await api.get(LAYOUTS)).status_code == (await api.delete(key)).status_code == 403
        assert (await send(BULK + "/columns")).status_code == (await send(LAYOUTS, payload=explained())).status_code == 403
    await login(1)
    assert (await api.delete(key)).status_code == 204 and (await api.get(LAYOUTS)).json() == []
    assert (await send(BULK + "/preview")).status_code == 422 and len((await api.get(f"{EXAMS}/{ids[2]}")).json()) == 1
