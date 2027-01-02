"""Exam documents are parsed in memory, checked against the chosen student and saved only after review."""
from io import BytesIO

import pytest
from fastapi import HTTPException
from openpyxl import Workbook
from sqlalchemy import text

from backend.app.services.exam_files import MAX_PDF, exam_template, fold, parse_exam, read_tables, same_person
from backend.app.tests.test_calendar_portal import pdf_file, portal, scope

EXAMS = "/api/v1/guidance/exams"
PREVIEW = EXAMS + "/preview"
HEADER = ["Ders", "Konu Adı", "SS", "D", "Y", "%"]
ROWS = [["Türkçe", "Paragraf", 10, 7, 2, 70], ["Matematik", "Problemler", 5, 4, 0, 80]]


def csv_file(*rows, encoding="utf-8-sig"):
    return "\n".join(";".join(str(c) for c in row) for row in rows).encode(encoding)


def xlsx_file(*rows):
    book = Workbook()
    for row in rows:
        book.active.append(row)
    data = BytesIO()
    book.save(data)
    return data.getvalue()


def pdf_with_table(rows, heading=(), pages=1):
    """Smallest text PDF with a ruled table. Built-in fonts cover ASCII only."""
    edges = [40, 140, 300, 350, 400, 450, 500]
    commands = [f"BT /F1 10 Tf 40 {780 - 16 * i} Td ({line}) Tj ET" for i, line in enumerate(heading)]
    top = 700
    for index in range(len(rows) + 1):
        commands.append(f"40 {top - 20 * index} m 500 {top - 20 * index} l S")
    for x in edges:
        commands.append(f"{x} {top} m {x} {top - 20 * len(rows)} l S")
    for index, row in enumerate(rows):
        for x, value in zip(edges, row):
            commands.append(f"BT /F1 10 Tf {x + 4} {top - 14 - 20 * index} Td ({value}) Tj ET")
    stream = "\n".join(commands)
    kids = " ".join(f"{5 + i} 0 R" for i in range(pages))
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>", f"<< /Type /Pages /Kids [{kids}] /Count {pages} >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream",
        *["<< /Type /Page /Parent 2 0 R /MediaBox [0 0 600 800] /Contents 4 0 R "
          "/Resources << /Font << /F1 3 0 R >> >> >>"] * pages,
    ]
    output, offsets = "%PDF-1.4\n", []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(output))
        output += f"{number} 0 obj\n{body}\nendobj\n"
    start = len(output)
    output += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n" + "".join(f"{o:010} 00000 n \n" for o in offsets)
    output += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF\n"
    return output.encode("ascii")


def rejected(name, data):
    with pytest.raises(HTTPException) as caught:
        parse_exam(name, data)
    return caught.value


@pytest.mark.parametrize("name,data", [
    ("a.csv", csv_file(HEADER, *ROWS)), ("a.csv", csv_file(HEADER, *ROWS, encoding="cp1254")),
    ("a.XLSX", xlsx_file(HEADER, *ROWS)),
    ("a.csv", csv_file(["DERS", "KONU", "DOĞRU", "YANLIŞ", "BOŞ"], ["Türkçe", "Paragraf", 7, 2, 1],
                       ["Matematik", "Problemler", 4, 0, 1])),
])
def test_blank_is_derived_and_turkish_headers_match(name, data):
    assert parse_exam(name, data)["topics"] == [
        dict(topic="Türkçe · Paragraf", correct=7, wrong=2, blank=1),
        dict(topic="Matematik · Problemler", correct=4, wrong=0, blank=1)]


def test_details_totals_and_merged_lessons():
    result = parse_exam("a.xlsx", xlsx_file(
        ["Öğrenci Adı Soyadı:", "AYŞE IŞIK"], ["Sınav Adı:", "TYT 3"], ["Sınav Tarihi:", "05.01.2024"], HEADER, *ROWS,
        [None, "Fonksiyonlar", 4, 1, 1, 25], ["Matematik", "Toplam-Çarpım Sembolü", 2, 2, 0, 100],
        ["Toplam", None, 21, 14, 3, None]))
    assert result["student_name"] == "AYŞE IŞIK" and result["title"] == "TYT 3"
    assert result["exam_date"].isoformat() == "2024-01-05"
    assert [t["topic"] for t in result["topics"]][2:] == ["Matematik · Fonksiyonlar", "Matematik · Toplam-Çarpım Sembolü"]


@pytest.mark.parametrize("rows,reason", [
    ([["Fen", "Optik", 5, 4, 2, 80]], "soru sayısını tutmuyor"),
    ([["Fen", "Optik", 5, 4, 1, 20]], "yüzde"),
    ([["Fen", "Optik", 5, "", 1, ""]], "eksik"),
    ([["Fen", "Optik", 5, -1, 1, ""]], "geçersiz"),
    ([["Fen", "Optik", 5, 2.5, 1, ""]], "geçersiz"),
    ([["Fen", "Optik", 0, 0, 0, ""]], "sıfır"),
    ([["Fen", "", 5, 4, 1, 80]], "adı eksik"),
    ([["", "Optik", 5, 4, 1, 80]], "adı eksik"),
    ([["Fen", "Optik", 5, 4, 1, 80], ["FEN", "OPTİK", 5, 4, 1, 80]], "tekrar"),
    ([["=1+1", "Optik", 5, 4, 1, 80]], "geçersiz metin"),
    ([["Fen", "Optik", 5, 4, 1, 80, 9]], "fazla sütun"),
    ([["Fen", f"Konu {i}", 1, 1, 0, 100] for i in range(101)], "en fazla 100 konu"),
    ([], "Sonuç tablosu bulunamadı"),
])
def test_inconsistent_rows_are_rejected(rows, reason):
    error = rejected("a.csv", csv_file(HEADER, *rows))
    assert error.status_code == 422 and reason in error.detail


GROUPED = ["Konu Adı", "SS", "D", "Y", "%"]
SECTIONS = [["TYT TÜRKÇE TESTİ (40 Soru)"], GROUPED, ["Paragraf", 10, 7, 2, 70], ["Türkçe Toplamı", 10, 7, 2, 70],
            ["Matematik"], GROUPED, ["Toplam-Çarpım Sembolü", 5, 4, 0, 80], ["Toplam", 15, 11, 2, None]]
GROUPED_TOPICS = [dict(topic="TYT TÜRKÇE TESTİ · Paragraf", correct=7, wrong=2, blank=1),
                  dict(topic="Matematik · Toplam-Çarpım Sembolü", correct=4, wrong=0, blank=1)]


@pytest.mark.parametrize("name,build", [("a.csv", csv_file), ("a.xlsx", xlsx_file)])
def test_lesson_titles_replace_the_lesson_column(name, build):
    rows = [["" if c is None else c for c in row] for row in SECTIONS] if name == "a.csv" else SECTIONS
    result = parse_exam(name, build(["Öğrenci Adı Soyadı:", "AYŞE IŞIK"], *rows))
    assert result["topics"] == GROUPED_TOPICS and result["student_name"] == "AYŞE IŞIK"
    # Başlık satırı bir kez yazılıp yalnız ders başlıkları değişebilir.
    once = parse_exam(name, build(GROUPED, ["Fizik"], ["Optik", 4, 2, 1, 50], ["Ders: Havacılık"], ["Uçuş", 2, 1, 1, 50]))
    assert [t["topic"] for t in once["topics"]] == ["Fizik · Optik", "Havacılık · Uçuş"]


@pytest.mark.parametrize("rows,reason", [
    ([GROUPED, ["Optik", 4, 2, 1, 50]], "hangi derse ait"),
    ([["Konu Analizi"], GROUPED, ["Optik", 4, 2, 1, 50]], "hangi derse ait"),
    ([["Fizik"], GROUPED, ["Optik", 4, 2, 1, 50], GROUPED, ["Mol", 4, 2, 1, 50]], "hangi derse ait"),
    ([["Fizik"], GROUPED, ["Optik", 4, 2, 1, 50], ["Kuvvet"], ["Isı", 4, 2, 1, 50]], "Sonuç değerleri eksik"),
    ([["Fizik"], GROUPED, ["Kimya", 4, 2, 1, 50]], "ders toplamı mı konu mu"),
    ([["Fizik"], GROUPED, ["Optik", 4, 2, 1, 50], ["OPTİK", 4, 2, 1, 50]], "tekrar"),
    ([["Fizik"], GROUPED + GROUPED, ["Optik", 4, 2, 1, 50, "Mol", 4, 2, 1, 50]], "birden fazla kez"),
])
def test_unclear_sections_are_rejected(rows, reason):
    assert reason in rejected("a.csv", csv_file(*rows)).detail
    assert reason in rejected("a.xlsx", xlsx_file(*rows)).detail


def test_pdf_sections_and_headerless_table():
    header = ["Konu Adi", "SS", "D", "Y", "%"]
    rows = [["Turkce"], header, ["Paragraf", 4, 2, 1, 50], ["Fizik"], header, ["Optik", 3, 3, 0, 100]]
    result = parse_exam("a.pdf", pdf_with_table(rows, ["Adi Soyadi: AYSE ISIK"]))
    assert [t["topic"] for t in result["topics"]] == ["Turkce · Paragraf", "Fizik · Optik"]
    assert result["student_name"] == "AYSE ISIK" and result["skipped_tables"] == 0
    # Ders adı tablonun dışında yazıyorsa hangi bölüme ait olduğu doğrulanamaz.
    assert "hangi derse ait" in rejected("a.pdf", pdf_with_table(rows[1:3], ["Turkce"])).detail


def test_separate_title_tables_and_mixed_documents():
    title, body, more = [["Fizik"]], [GROUPED, ["Optik", "4", "2", "1", "50"]], [["Kuvvet", "4", "2", "1", "50"]]
    topics, _, _, skipped = read_tables([title, body, more], merged=True)
    assert [t["topic"] for t in topics] == ["Fizik · Optik", "Fizik · Kuvvet"] and skipped == 0
    topics, *_ = read_tables([title, body, [["Kimya"]], more], merged=True)
    assert topics[1]["topic"] == "Kimya · Kuvvet"
    with pytest.raises(HTTPException, match="hangi derse ait"):
        read_tables([title, body, [["Açıklama"]], more], merged=True)
    # Ders sütunu olan belgede derssiz tablo eskisi gibi alınmaz ve atlandığı bildirilir.
    listed = [HEADER, ["Fizik", "Optik", "4", "2", "1", "50"]]
    topics, _, _, skipped = read_tables([listed, body], merged=True)
    assert [t["topic"] for t in topics] == ["Fizik · Optik"] and skipped == 1


def test_semicolon_rows_may_use_decimal_commas():
    topic = "Sözcükte, cümlede, dizede, paragrafta, metinde anlam"
    lesson_column = csv_file(HEADER, ["Türkçe", topic, 3, 2, 1, "66,67"], ["Türkçe", "Yazım", 8, 5, 1, "% 62,5"])
    grouped = csv_file(["Türkçe"], GROUPED, [topic, 3, 2, 1, "66,67"], ["Yazım", 8, 5, 1, "% 62,5"])
    for data in (lesson_column, grouped):
        assert [t["correct"] for t in parse_exam("a.csv", data)["topics"]] == [2, 5]
    assert "yüzde" in rejected("a.csv", csv_file(HEADER, ["Türkçe", topic, 3, 2, 1, "33,33"])).detail


def test_multiple_students_and_unsafe_files_are_rejected():
    several = csv_file(["Öğrenci", *HEADER], ["Ayşe Işık", *ROWS[0]], ["Ali Can", *ROWS[1]])
    assert "birden fazla öğrenci" in rejected("a.csv", several).detail
    assert rejected("a.csv", b"x" * 1048577).status_code == 413
    assert rejected("a.pdf", b"%PDF-" + b"x" * MAX_PDF).status_code == 413
    assert rejected("a.csv", b"a\0b").status_code == 415
    assert rejected("a.exe", b"MZ").status_code == 415
    assert rejected("a.pdf", b"not a pdf").status_code == 415
    assert rejected("a.pdf", b"%PDF-1.4 broken").status_code in (400, 422)
    assert rejected("a.xlsx", b"not a workbook").status_code == 400
    assert "Formül" in rejected("a.xlsx", xlsx_file(HEADER, ["Fen", "Optik", "=2+3", 4, 1, 80])).detail
    assert "taranmış" in rejected("a.pdf", pdf_file()["file"][1]).detail


def test_pdf_table_and_page_limits():
    header = ["Ders", "Konu", "SS", "D", "Y", "%"]
    rows = [header, ["Fizik", "Optik", 4, 2, 1, 50], ["", "Kuvvet", 3, 3, 0, 100]]
    heading = ["Ogrenci Adi Soyadi: AYSE ISIK Sinif: 12-A", "Sinav Tarihi: 05.01.2024"]
    result = parse_exam("sonuc.pdf", pdf_with_table(rows, heading))
    assert result["topics"] == [dict(topic="Fizik · Optik", correct=2, wrong=1, blank=1),
                                dict(topic="Fizik · Kuvvet", correct=3, wrong=0, blank=0)]
    assert result["exam_date"].isoformat() == "2024-01-05"
    people = ["Adi Soyadi: AYSE ISIK", "Adi Soyadi: ALI CAN"]
    assert "birden fazla öğrenci" in rejected("a.pdf", pdf_with_table(rows, people)).detail
    assert rejected("a.pdf", pdf_with_table(rows, pages=11)).status_code == 413
    assert "tekrar" in rejected("a.pdf", pdf_with_table(rows, pages=2)).detail


def test_names_ignore_case_and_accents_but_not_people():
    assert fold("IŞIK İnci") == "isik inci"
    assert same_person("IŞIK AYŞE", "Ayşe", "Işık")
    assert same_person("Ali Can", "Ayşe", "Işık") is False
    assert same_person("A*** I***", "Ayşe", "Işık") is None


@pytest.mark.parametrize("extension", ["csv", "xlsx"])
def test_template_is_a_valid_document(extension):
    result = parse_exam("ornek." + extension, exam_template(extension).body)
    assert len(result["topics"]) == 5 and result["student_name"] is None


@pytest.mark.asyncio
async def test_preview_permissions_scope_and_save(portal):
    api, login, ids, conn = portal
    tenant = (await api.get("/users/me")).json()["tenant_id"]
    await scope(conn, tenant)
    await conn.execute(text("UPDATE users SET first_name='Ayşe', last_name='Işık' WHERE id=:id"), {"id": ids[2]})
    await scope(conn, None)

    async def preview(data, student=ids[2], name="sonuc.csv"):
        return await api.post(PREVIEW, data={"student_id": student}, files={"file": (name, data)})

    document = csv_file(["Öğrenci", "AYŞE IŞIK"], HEADER, *ROWS)
    other = csv_file(["Öğrenci", "Ali Can"], HEADER, *ROWS)
    result = await preview(document)
    assert result.status_code == 200
    body = result.json()
    assert body["name_checked"] and body["divisor"] == 4 and body["title"] is None
    assert not (await preview(csv_file(HEADER, *ROWS))).json()["name_checked"]
    assert "eşleşmiyor" in (await preview(other)).json()["detail"]
    assert (await preview(document, ids[5])).status_code == 404
    assert (await preview(document, ids[0])).status_code == 404
    # Önizleme kayıt oluşturmaz. Kayıt mevcut API ile yapılır ve yeniden okunur.
    assert (await api.get(EXAMS + "/" + ids[2])).json() == []
    saved = await api.post(EXAMS, json=dict(student_id=ids[2], title="TYT 1", exam_date="2024-01-01", topics=body["topics"]))
    assert saved.status_code == 201 and saved.json()["net"] == 10.5
    assert (await api.get(EXAMS + "/" + ids[2])).json()[0]["topics"] == body["topics"]
    assert (await api.get(EXAMS + "/template?extension=xlsx")).headers["cache-control"] == "no-store"
    assert (await api.get(EXAMS + "/template?extension=exe")).status_code == 422
    for index in (2, 3):
        await login(index)
        assert (await preview(document)).status_code == 403
        assert (await api.get(EXAMS + "/template?extension=csv")).status_code == 403
    await login(5)
    assert (await preview(document)).status_code == 404
    api.headers.clear()
    assert (await preview(document)).status_code in (401, 403)
