"""Bounded in-memory spreadsheet reading and the student list download. No credentials and no role fields."""
import csv
from io import BytesIO, StringIO
from zipfile import ZipFile

from fastapi import HTTPException, Response
from openpyxl import Workbook, load_workbook

COLUMNS = {
    "first": "Ad", "last": "Soyad", "email": "E-posta", "grade": "Sınıf", "number": "Öğrenci No",
    "parent_first": "Veli Adı", "parent_last": "Veli Soyadı", "parent_email": "Veli E-postası", "parent_phone": "Veli Telefonu",
}
LIST = tuple(COLUMNS.values())[:5]  # The downloaded list leaves the parents out. The empty example has every column.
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


def safe(value):
    """A value that starts like a formula would run when the file is opened."""
    value = (value or "").strip()
    return "'" + value if value.startswith(("=", "+", "-", "@")) else value


def export_students(rows, extension, header=LIST):
    if extension == "csv":
        stream = StringIO(newline="")
        writer = csv.writer(stream, delimiter=";", quoting=csv.QUOTE_ALL)
        writer.writerow(header)
        writer.writerows([safe(v) for v in row] for row in rows)
        data = stream.getvalue().encode("utf-8-sig")
        mime = "text/csv"
    else:
        book = Workbook()
        book.active.append(header)
        for column in "ABCDEFGHI"[:len(header)]:
            book.active.column_dimensions[column].number_format = "@"  # Keeps 0042 and 12-1 as they are typed.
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
