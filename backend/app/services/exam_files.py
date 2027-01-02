"""Read one student's exam table in memory. Uploaded files are never written to disk."""
import csv
import re
import unicodedata
from datetime import date, datetime
from io import BytesIO, StringIO

import pdfplumber
from fastapi import HTTPException, Response
from openpyxl import Workbook

from ..core.config import APP_TZ
from .student_files import MAX_BYTES, sheet_rows

MAX_PDF = 5 * MAX_BYTES
MAX_PAGES = 10
MAX_ROWS = 400
MAX_TOPICS = 100
MAX_TOPIC_LENGTH = 200
SEPARATOR = " · "

ALIASES = {
    "lesson": {"ders", "ders adi", "test", "test adi"},
    "topic": {"konu", "konu adi", "kazanim"},
    "total": {"ss", "soru", "soru sayisi"},
    "correct": {"d", "ds", "dogru", "dogru sayisi"},
    "wrong": {"y", "ys", "yanlis", "yanlis sayisi"},
    "blank": {"b", "bs", "bos", "bos sayisi"},
    "percent": {"%", "yuzde", "basari", "basari %", "% basari", "basari yuzdesi"},
    "student": {"ogrenci", "ogrenci adi", "ogrenci adi soyadi", "ad soyad", "adi soyadi"},
    "number": {"ogrenci no", "ogrenci numarasi", "numara", "tc kimlik no", "t.c. kimlik no"},
}
TOTALS = {"toplam", "genel toplam", "ara toplam"}
SECTION_TOTALS = {"ders toplami", "bolum toplami", "test toplami"}
# Ders sütunu olmayan belgelerde bölüm başlığı sayılabilecek adlar. Başka adlar "Ders: ..." diye yazılmalıdır.
LESSON_NAMES = (
    "Türkçe", "Türk Dili ve Edebiyatı", "Edebiyat", "Matematik", "Temel Matematik", "Geometri",
    "Fen Bilimleri", "Fen Bilgisi", "Fizik", "Kimya", "Biyoloji",
    "Sosyal Bilimler", "Sosyal Bilgiler", "Tarih", "Coğrafya", "Felsefe", "Felsefe Grubu", "Psikoloji", "Sosyoloji", "Mantık",
    "Din Kültürü", "Din Kültürü ve Ahlak Bilgisi", "T.C. İnkılap Tarihi ve Atatürkçülük", "İnkılap Tarihi",
    "Yabancı Dil", "İngilizce", "Almanca", "Fransızca", "Arapça", "Rusça",
    "Türk Dili ve Edebiyatı Sosyal Bilimler",
)
EXAM_WORDS = {"tyt", "ayt", "ydt", "yks", "lgs", "test", "testi", "dersi"}
LESSON_LABEL = re.compile(r"ders(?:\s+ad[ıi])?\s*:\s*(.+)", re.I)
NO_LESSON = "Konuların üstünde Türkçe veya Matematik gibi açık bir ders başlığı ya da ayrı bir Ders sütunu olmalı."
TEMPLATE_HEADER = ("Ders", "Konu Adı", "SS", "D", "Y", "%")
TEMPLATE_ROWS = (
    ("Türkçe", "Paragrafta Anlam", 12, 9, 2), ("Türkçe", "Yazım Kuralları", 4, 3, 1),
    ("Matematik", "Problemler", 10, 6, 2), ("Matematik", "Fonksiyonlar", 5, 4, 0),
    ("Fizik", "Optik", 4, 2, 1),
)

NAME = re.compile(r"(?:\bÖğrenci(?:nin)?(?:\s+Ad[ıi](?:\s+(?:ve\s+)?Soyad[ıi])?)?|\bAd[ıi]?\s+(?:ve\s+)?Soyad[ıi]?)\s*:\s*(.+)", re.I)
OTHER_PERSON = re.compile(r"veli|anne|baba|öğretmen|danışman|müdür", re.I)
NEXT_LABEL = re.compile(
    r"\s{2,}|\s+(?=(?:T\.?\s*C|No|Numaras[ıi]|Numara|Öğrenci|S[ıi]n[ıi]f[ıi]?|Şubesi|Şube|Okulu?|S[ıi]nav[ıi]?|Deneme"
    r"|Tarihi?|Kitapç[ıi]k|Velisi|Veli|Anne|Baba)\b)|[,;|\d]", re.I)
DATE = re.compile(r"(?:^|S[ıi]nav\s+|Deneme\s+)Tarihi?\s*:\s*(\d{1,2})[./-](\d{1,2})[./-](\d{4})", re.I | re.M)
TITLE = re.compile(r"(?:S[ıi]nav|Deneme)(?:[ıi]n)?\s+Ad[ıi]\s*:\s*(.+?)(?=\s+(?:S[ıi]nav\s+)?Tarihi?\s*:|$)", re.I | re.M)


def fail(message, code=422):
    raise HTTPException(code, message)


def fold(value):
    """Compare Turkish headers and names without case, dots or accents."""
    letters = unicodedata.normalize("NFKD", " ".join(value.split()).lower())
    return "".join(c for c in letters if not unicodedata.combining(c)).replace("ı", "i")


def cell_text(value):
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, (date, datetime)):
        return value.strftime("%d.%m.%Y")
    return " ".join(str(value).split())


def csv_rows(data):
    if b"\0" in data:
        fail("Dosya metin tabanlı bir CSV değil.", 415)
    try:
        content = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        content = data.decode("cp1254")  # Excel'in Türkçe CSV kaydı
    return csv.reader(StringIO(content, newline=""), delimiter=csv_delimiter(content), strict=True)


def csv_delimiter(content):
    """The result header decides. Decimal commas and commas in topic names must not outvote it."""
    for line in content.splitlines():
        for mark in ";\t,":
            if find_columns([cell.strip(' "') for cell in line.split(mark)], grouped=True):
                return mark
    return max(";\t,", key=content.count)


def pdf_pages(data, limit):
    """Return the tables and the text of every page."""
    if not data.startswith(b"%PDF-"):
        fail("Dosya geçerli bir PDF değil.", 415)
    pages = []
    with pdfplumber.open(BytesIO(data)) as pdf:
        if len(pdf.pages) > limit:
            fail(f"PDF en fazla {limit} sayfa olabilir.", 413)
        for page in pdf.pages:
            if len(page.chars) > 20000 or len(page.lines) + len(page.rects) + len(page.curves) > 5000:
                fail("PDF sayfası çok yoğun. Excel veya CSV dosyası yükleyin.", 413)
            text = page.extract_text() or ""
            pages.append(([[[cell_text(c) for c in row] for row in table] for table in page.extract_tables()], text))
            page.close()
    if not "".join(text for _, text in pages).strip():
        fail("PDF taranmış görüntü içeriyor. Metin tabanlı PDF, Excel veya CSV yükleyin.")
    return pages


def pdf_content(data):
    pages = pdf_pages(data, MAX_PAGES)
    return [table for tables, _ in pages for table in tables], "\n".join(text for _, text in pages)


def find_columns(cells, grouped=False):
    """Return the column positions when the row is a result header.

    `grouped` also accepts a header without a lesson column, lessons are then written as section titles.
    """
    found = {}
    for index, cell in enumerate(cells):
        name = fold(cell).rstrip(".:* ")
        for key, names in ALIASES.items():
            if name in names:
                found.setdefault(key, []).append(index)
    if not {"topic", "correct", "wrong"} <= found.keys() or not {"total", "blank"} & found.keys():
        return None
    if not grouped and "lesson" not in found:
        return None
    if any(len(places) > 1 for places in found.values()):
        fail("Aynı sütun başlığı birden fazla kez var. Dosyada tek sınav sonucu olmalı.")
    return {key: places[0] for key, places in found.items()}


def lesson_key(value):
    """Reduce a title such as "TYT TÜRKÇE TESTİ (40 Soru)" to its lesson name."""
    words = re.findall(r"[a-z0-9]+", fold(re.sub(r"\([^)]*\)", " ", value)).replace(".", ""))
    return " ".join(word for word in words if word not in EXAM_WORDS and not word.isdigit())


LESSONS = {lesson_key(name) for name in LESSON_NAMES}


def section_title(cells):
    """Return the lesson when the row holds nothing but an explicit lesson title."""
    filled = [cell for cell in cells if cell]
    if len(filled) != 1:
        return None
    if match := LESSON_LABEL.fullmatch(filled[0]):
        return match[1].strip()
    return re.sub(r"\s*\([^)]*\)", "", filled[0]).strip(" .:-") if lesson_key(filled[0]) in LESSONS else None


def section_total(topic):
    name = fold(topic)
    return name in SECTION_TOTALS or (name.endswith((" toplam", " toplami")) and lesson_key(name.rpartition(" ")[0]) in LESSONS)


def percent_matches(raw, correct, wrong, total):
    try:
        value = float(raw.replace("%", "").replace(",", ".").strip())
    except ValueError:
        return False
    # Belgeler yüzdeyi doğru sayısından veya netten hesaplayabilir. Excel yüzdeyi 0–1 arasında saklar.
    expected = [100 * right / total for right in (correct, correct - wrong / 4, correct - wrong / 3)]
    values = [value, value * 100] if value <= 1 else [value]
    return any(abs(v - e) <= 1 for v in values for e in expected)


def read_topic(row, where, lesson):
    topic = row.get("topic", "")
    if not lesson or not topic:
        fail(f"{where} ders veya konu adı eksik.")
    if any(not v.isprintable() or v.startswith(("=", "+", "@")) for v in (lesson, topic)):
        fail(f"{where} geçersiz metin var.")
    counts = {}
    for key, label in (("total", "soru sayısı"), ("correct", "doğru"), ("wrong", "yanlış"), ("blank", "boş")):
        if key not in row:
            continue
        if not re.fullmatch(r"[0-9]{1,3}", row[key]) or int(row[key]) > 500:
            fail(f"{where} {label} değeri eksik veya geçersiz.")
        counts[key] = int(row[key])
    correct, wrong = counts["correct"], counts["wrong"]
    total = counts.get("total", correct + wrong + counts.get("blank", 0))
    blank = counts.get("blank", total - correct - wrong)
    if total == 0:
        fail(f"{where} soru sayısı sıfır.")
    if blank < 0 or correct + wrong + blank != total:
        fail(f"{where} doğru, yanlış ve boş toplamı soru sayısını tutmuyor.")
    if row.get("percent") and not percent_matches(row["percent"], correct, wrong, total):
        fail(f"{where} yüzde değeri soru sayılarıyla uyuşmuyor.")
    name = lesson + SEPARATOR + topic
    if len(name) > MAX_TOPIC_LENGTH:
        fail(f"{where} ders ve konu adı {MAX_TOPIC_LENGTH} karakteri aşıyor.")
    return dict(topic=name, correct=correct, wrong=wrong, blank=blank)


def read_tables(tables, merged):
    """Collect topics from result tables. `merged` allows lesson cells spanning several rows.

    A document is read as grouped only when none of its tables has a lesson column. There a repeated header needs
    its own lesson title. `titled` is true from the title until its first topic, so a section whose title could
    not be read is refused instead of joining the previous lesson.
    """
    grouped = not any(find_columns(row) for table in tables for row in table)
    columns, width, lesson, titled = None, 0, "", False
    topics, seen, names, numbers, preface = [], set(), {}, set(), []
    skipped = line = 0
    for table in tables:
        if not table:
            continue
        start = next((i for i, row in enumerate(table) if find_columns(row, grouped)), None)
        if start is None and not (columns and len(table[0]) == width):
            line += len(table)
            # PDF ders başlığını sonuçların üstünde tek satırlık ayrı bir tablo olarak çizebilir.
            title = section_title(table[0]) if grouped and len(table) == 1 else None
            if grouped:
                lesson, titled = title or "", bool(title)
            if not title:
                preface.extend(table)
                skipped += 1
            continue
        for index, cells in enumerate(table):
            line += 1
            if line > MAX_ROWS:
                fail(f"Dosyada en fazla {MAX_ROWS} satır olabilir.", 413)
            if not any(cells):
                continue
            if start is not None and index < start:
                title = section_title(cells) if grouped else None
                if title:
                    lesson, titled = title, True
                else:
                    preface.append(cells)
                continue
            header = find_columns(cells, grouped)
            if header:
                if grouped and not titled:
                    lesson = ""
                columns, width = header, len(cells)
                continue
            where = f"{line}. satırda"
            if grouped and (title := section_title(cells)):
                lesson, titled = title, True
                continue
            if any(cells[width:]):
                fail(f"{where} başlıktan fazla sütun var.")
            row = {key: cells[place] if place < len(cells) else "" for key, place in columns.items()}
            own, topic = fold(cells[0] if grouped else row["lesson"]), fold(row["topic"])
            if own in TOTALS or topic in TOTALS or (not topic and "toplam" in own.split()):
                continue
            if grouped:
                if section_total(row["topic"]):
                    continue
                if sum(map(bool, cells)) == 1:
                    fail(f"{where} yalnız “{next(filter(None, cells))[:60]}” yazıyor. Sonuç değerleri eksik veya ders başlığı "
                         "tanınmadı. Başlıksa “Ders: ” ile başlatın.")
                if lesson_key(row["topic"]) in LESSONS:
                    fail(f"{where} “{row['topic'][:60]}” ders toplamı mı konu mu anlaşılamadı. Belgeye ayrı Ders sütunu ekleyin.")
                if not lesson:
                    fail(f"{where} konunun hangi derse ait olduğu yazmıyor. {NO_LESSON}")
                titled = False
            if row.get("student"):
                names[fold(row["student"])] = row["student"]
            if row.get("number"):
                numbers.add(row["number"])
            if not grouped:
                lesson = row["lesson"] or (lesson if merged else "")
            result = read_topic(row, where, lesson)
            if fold(result["topic"]) in seen:
                fail(f"{where} aynı ders ve konu tekrar ediyor: {result['topic']}")
            seen.add(fold(result["topic"]))
            topics.append(result)
            if len(topics) > MAX_TOPICS:
                fail(f"Bir denemede en fazla {MAX_TOPICS} konu olabilir. Oturumları ayrı dosyalarda yükleyin.")
    if len(numbers) > 1:
        fail("Dosyada birden fazla öğrenci var. Her öğrenci için ayrı dosya yükleyin.")
    return topics, names, preface, skipped


def read_details(text, names):
    """Read optional labelled values printed above the table."""
    for line in text.splitlines():
        match = NAME.search(line)
        if match and not OTHER_PERSON.search(line[:match.start(1)]):
            name = NEXT_LABEL.split(match[1].strip(), maxsplit=1)[0].strip(" .:-")
            if name:
                names[fold(name)] = name
    if len(names) > 1:
        fail("Dosyada birden fazla öğrenci var. Her öğrenci için ayrı dosya yükleyin.")
    exam_date = None
    if match := DATE.search(text):
        try:
            exam_date = date(int(match[3]), int(match[2]), int(match[1]))
        except ValueError:
            fail("Belgedeki sınav tarihi geçersiz.")
        if exam_date > datetime.now(APP_TZ).date():
            fail("Belgedeki sınav tarihi gelecekte.")
    title = TITLE.search(text)
    return next(iter(names.values()), None), title and title[1].strip()[:100], exam_date


def file_kind(filename, data):
    """Check the extension and size before anything is read."""
    kind = filename.lower().rpartition(".")[2]
    if kind not in ("pdf", "xlsx", "csv"):
        fail("Yalnız metin tabanlı .pdf, .xlsx ve .csv dosyaları yüklenebilir.", 415)
    limit = MAX_PDF if kind == "pdf" else MAX_BYTES
    if len(data) > limit:
        fail(f"Dosya {limit // MAX_BYTES} MB sınırını aşıyor.", 413)
    return kind


def text_rows(kind, data, limit):
    rows = []
    for row in sheet_rows(data) if kind == "xlsx" else csv_rows(data):
        if len(rows) >= limit:
            fail(f"Dosyada en fazla {limit} satır olabilir.", 413)
        rows.append([cell_text(c) for c in row])
    return rows


def preface_text(preface):
    """Write the cells above a table as the labelled lines a PDF would contain."""
    lines = [[c for c in row if c] for row in preface]
    return "\n".join(f"{c[0].rstrip(': ')}: {c[1]}" if len(c) == 2 else " ".join(c) for c in lines)


def parse_exam(filename, data):
    kind = file_kind(filename, data)
    try:
        text = ""
        if kind == "pdf":
            tables, text = pdf_content(data)
        else:
            tables = [text_rows(kind, data, MAX_ROWS)]
        topics, names, preface, skipped = read_tables(tables, merged=kind != "csv")
        if not topics:
            fail("Sonuç tablosu bulunamadı. Konu, Doğru ve Yanlış ile Soru Sayısı veya Boş sütunları olmalı. "
                 "Ders ayrı sütunda veya konuların üstünde başlık olarak yazmalı.")
        if kind != "pdf":
            text = preface_text(preface)
        student, title, exam_date = read_details(text, names)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(400, "Dosya okunamadı. Örnek dosyanın biçimini kullanın.") from exc
    return dict(student_name=student, title=title, exam_date=exam_date, topics=topics, skipped_tables=skipped)


def same_person(written, first, last):
    """None means the document masks the name and it cannot be compared."""
    if "*" in written:
        return None
    return sorted(fold(written).split()) == sorted(fold(f"{first} {last}").split())


def exam_template(extension):
    rows = [(*row, round(100 * row[3] / row[2])) for row in TEMPLATE_ROWS]
    return sheet_download([TEMPLATE_HEADER, *rows], "ornek-deneme", extension)


def sheet_download(rows, name, extension):
    if extension == "csv":
        stream = StringIO(newline="")
        csv.writer(stream, delimiter=";").writerows(rows)
        data = stream.getvalue().encode("utf-8-sig")
        mime = "text/csv"
    else:
        book = Workbook()
        for row in rows:
            book.active.append(row)
        buffer = BytesIO()
        book.save(buffer)
        data = buffer.getvalue()
        mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    return Response(data, media_type=mime, headers={
        "Content-Disposition": f'attachment; filename="{name}.{extension}"', "Cache-Control": "no-store"})
