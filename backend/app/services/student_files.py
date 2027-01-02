"""Bounded in-memory spreadsheet transfer. Never accept credentials or role fields."""
import csv
from io import BytesIO, StringIO
from zipfile import ZipFile

from fastapi import HTTPException, Response
from openpyxl import Workbook, load_workbook
from pydantic import EmailStr, TypeAdapter, ValidationError

HEADER = ("Ad", "Soyad", "E-posta", "Sınıf")
EMAIL = TypeAdapter(EmailStr)
MAX_BYTES = 1024 * 1024


def sheet_rows(data, strict=True):
    """Not strict: read the first of several sheets and take the saved results of formulas."""
    with ZipFile(BytesIO(data)) as archive:
        entries = archive.infolist()
        if len(entries) > 100 or sum(f.file_size for f in entries) > 5 * MAX_BYTES:
            raise HTTPException(413, "Açılmış Excel dosyası çok büyük.")
        if any(f.filename.lower().endswith(".bin") for f in entries):
            raise HTTPException(422, "Makrolu dosya yüklenemez.")
    book = load_workbook(BytesIO(data), read_only=True, keep_links=False, data_only=not strict)
    try:
        if strict and len(book.worksheets) != 1:
            raise HTTPException(422, "Dosyada yalnız bir sayfa olmalı.")
        sheet = book.worksheets[0]
        sheet.reset_dimensions()
        for row in sheet.iter_rows():
            if strict and any(c.data_type in ("f", "e") for c in row):
                raise HTTPException(422, "Formül ve hatalı hücre kabul edilmez.")
            yield [c.value for c in row]
    finally:
        book.close()


def parse_students(filename, data):
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "Dosya 1 MB sınırını aşıyor.")
    try:
        if filename.lower().endswith(".xlsx"):
            rows = sheet_rows(data)
        elif filename.lower().endswith(".csv"):
            stream = StringIO(data.decode("utf-8-sig"), newline="")
            delimiter = ";" if ";" in stream.readline() else ","
            stream.seek(0)
            rows = csv.reader(stream, delimiter=delimiter, strict=True)
        else:
            raise HTTPException(415, "Yalnız .xlsx ve UTF-8 .csv dosyaları yüklenebilir.")
        if tuple(next(rows, ())) != HEADER:
            raise HTTPException(422, "Başlıklar Ad, Soyad, E-posta, Sınıf sırasıyla olmalı.")
        result = {}
        for line, row in enumerate(rows, start=2):
            if line > 101:
                raise HTTPException(422, "Bir seferde en fazla 100 satır yükleyin.")
            if not any(v is not None and str(v).strip() for v in row):
                continue
            cells = [str(v).strip() if v is not None else "" for v in row]
            if len(cells) == 3:
                cells.append("")
            if len(cells) != 4 or not all(cells[:3]) or any(len(v) > size or not v.isprintable()
                                      or v.startswith(("=", "+", "-", "@"))
                                      for v, size in zip(cells, (100, 100, 320, 20))):
                raise HTTPException(422, f"{line}. satırda eksik veya geçersiz değer var.")
            try:
                email = EMAIL.validate_python(cells[2]).lower()
            except ValidationError:
                raise HTTPException(422, f"{line}. satırda e-posta geçersiz.") from None
            if email in result:
                raise HTTPException(422, f"{line}. satırda tekrarlanan e-posta var.")
            result[email] = (cells[0], cells[1], cells[3])
        if not result:
            raise HTTPException(422, "Dosyada öğrenci satırı bulunamadı.")
        return result
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(400, "Dosya okunamadı. Şablonu ve biçimi kontrol edin.") from exc


def safe(value):
    """A value that starts like a formula would run when the file is opened."""
    value = (value or "").strip()
    return "'" + value if value.startswith(("=", "+", "-", "@")) else value


def export_students(rows, extension):
    if extension == "csv":
        stream = StringIO(newline="")
        writer = csv.writer(stream, delimiter=";", quoting=csv.QUOTE_ALL)
        writer.writerow(HEADER)
        writer.writerows([safe(v) for v in row] for row in rows)
        data = stream.getvalue().encode("utf-8-sig")
        mime = "text/csv"
    else:
        book = Workbook()
        book.active.append(HEADER)
        for row in rows:
            book.active.append([safe(v) for v in row])
        buffer = BytesIO()
        book.save(buffer)
        data = buffer.getvalue()
        mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    return Response(data, media_type=mime, headers={
        "Content-Disposition": f'attachment; filename="ogrenciler.{extension}"',
        "Cache-Control": "no-store",
    })
