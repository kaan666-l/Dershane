"""Busy hours of one teacher from an uploaded weekly program."""
import re
from datetime import datetime, time
from itertools import islice

from fastapi import HTTPException

from .student_files import sheet_rows
from .uploads import read_apart

COLUMNS = {"gün": "day", "başlangıç": "start", "bitiş": "end",
           "day_of_week": "day", "start_time": "start", "end_time": "end"}
CLOCK = re.compile(r"(\d{1,2})[:.](\d{2})(?:[:.]\d{2})?")
MAX_ROWS = 500
MAX_PAGES = 10


def columns(row):
    return [COLUMNS.get(str(cell).strip().lower()) for cell in row]


def clock(value):
    if isinstance(value, datetime):
        value = value.time()
    if isinstance(value, time):
        return value.replace(second=0, microsecond=0)
    hour, minute = CLOCK.fullmatch(str(value).strip()).groups()
    return time(int(hour), int(minute))


def day(value):
    if not float(value).is_integer():
        raise HTTPException(400, "Gün bir tam sayı olmalı.")
    return int(float(value))


def busy_hours(filename, data):
    """Return (weekday, start, end) for every filled row."""
    name, found = filename.lower(), []
    try:
        if name.endswith(".pdf"):
            # A table without the known headings holds day, start and end in its first three columns.
            for tables, _ in read_apart("pages", data, MAX_PAGES):
                for table in filter(None, tables):
                    head = columns(table[0])
                    places = [head.index(key) for key in ("day", "start", "end")] if {"day", "start", "end"} <= set(head) else [0, 1, 2]
                    found += [[row[place] for place in places] for row in table[1:] if len(row) > max(places)]
            found = [row for row in found if all(row)]
            if not found:
                raise HTTPException(400, "PDF içinde okunabilir bir ders programı tablosu bulunamadı.")
        else:
            rows = iter(read_apart("xls", data) if name.endswith(".xls") else islice(sheet_rows(data, strict=False), MAX_ROWS))
            head = columns(next(rows, ()))
            if not {"day", "start", "end"} <= set(head):
                raise HTTPException(400, "Excel dosyasında Gün, Başlangıç ve Bitiş sütunları bulunmalı.")
            places = [head.index(key) for key in ("day", "start", "end")]
            for row in rows:
                cells = [row[place] if place < len(row) else None for place in places]
                if any(cell not in (None, "") for cell in cells):
                    found.append(cells)
        return [(day(number), clock(start), clock(end)) for number, start, end in found]
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(400, "Program okunamadı. Dosya biçimini ve saatleri kontrol edin.") from exc
