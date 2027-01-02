"""Uploaded files are untrusted: they are read apart, scanned when a scanner exists, and stored only after both."""
import asyncio
import io
import json
import struct
import subprocess
import time
import zlib
from contextlib import asynccontextmanager
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from fastapi import HTTPException
from openpyxl import Workbook
from sqlalchemy import text

from backend.app.core.config import settings
from backend.app.main import app
from backend.app.services import uploads
from backend.app.services.exam_files import parse_exam
from backend.app.services.schedule_files import busy_hours
from backend.app.services.uploads import read_apart
from backend.app.tests.test_attendance_accounts import scope
from backend.app.tests.test_calendar_portal import pdf_file, pdf_store, portal

VIRUS = b"EICAR-STANDARD-ANTIVIRUS-TEST-FILE"  # Only the name of the public test file. The scanner here is a stand-in.
PAGE = b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 9 9]/Contents 4 0 R>>"


def pdf(*extra, catalog=b"", content=b"", trailer=b""):
    """A small PDF with one page. Further objects start at number 5."""
    body = b"<</Length %d/Filter/FlateDecode>>\nstream\n%s\nendstream" % (len(content), content)
    objects = [b"<</Type/Catalog/Pages 2 0 R%s>>" % catalog, b"<</Type/Pages/Kids[3 0 R]/Count 1>>", PAGE, body, *extra]
    data, places = b"%PDF-1.5\n", []
    for number, item in enumerate(objects, start=1):
        places.append(len(data))
        data += b"%d 0 obj\n%s\nendobj\n" % (number, item)
    start = len(data)
    data += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1) + b"".join(b"%010d 00000 n \n" % p for p in places)
    return data + b"trailer<</Size %d/Root 1 0 R%s>>\nstartxref\n%d\n%%%%EOF" % (len(objects) + 1, trailer, start)


def packed_pdf(hidden):
    """The same page, but the catalog and `hidden` (object 5) sit inside a compressed object stream (object 6)."""
    inner = [(1, b"<</Type/Catalog/Pages 2 0 R/OpenAction 5 0 R>>"), (5, hidden)]
    head = b" ".join(b"%d %d" % (number, sum(len(b) + 1 for _, b in inner[:i])) for i, (number, _) in enumerate(inner))
    stream = zlib.compress(head + b"\n" + b" ".join(b for _, b in inner))
    objects = {2: b"<</Type/Pages/Kids[3 0 R]/Count 1>>", 3: PAGE, 4: b"<</Length 0>>\nstream\n\nendstream",
               6: b"<</Type/ObjStm/N 2/First %d/Length %d/Filter/FlateDecode>>\nstream\n%s\nendstream" % (
                   len(head) + 1, len(stream), stream)}
    data, rows = b"%PDF-1.5\n", {0: (0, 0, 65535), 1: (2, 6, 0), 5: (2, 6, 1)}
    for number, item in objects.items():
        rows[number] = (1, len(data), 0)
        data += b"%d 0 obj\n%s\nendobj\n" % (number, item)
    rows[7] = (1, len(data), 0)
    table = zlib.compress(b"".join(struct.pack(">BIH", *rows[number]) for number in range(8)))
    return data + (b"7 0 obj\n<</Type/XRef/Size 8/W[1 4 2]/Root 1 0 R/Length %d/Filter/FlateDecode>>\nstream\n%s\nendstream"
                   b"\nendobj\nstartxref\n%d\n%%%%EOF" % (len(table), table, rows[7][1]))


def inflating(pattern, megabytes):
    pack, block = zlib.compressobj(9), pattern * (1024 ** 2 // len(pattern))
    return b"".join(pack.compress(block) for _ in range(megabytes)) + pack.flush()


def refusal(work, *args):
    with pytest.raises(HTTPException) as error:
        work(*args)
    return error.value.status_code, error.value.detail


SCRIPT = b"<</S/JavaScript/JS(app.alert\\(1\\))>>"


@pytest.mark.parametrize("data", [
    pdf(SCRIPT, catalog=b"/OpenAction 5 0 R"),
    pdf(b"<</S/Java#53cript/JS(x)>>", catalog=b"/OpenAction 5 0 R"),
    pdf(b"<</S/Launch/F(calc.exe)>>", catalog=b"/OpenAction 5 0 R"),
    pdf(b"<</Type/Filespec/F(a.exe)/EF<</F 4 0 R>>>>", catalog=b"/Names<</EmbeddedFiles<</Names[(a) 5 0 R]>>>>"),
    packed_pdf(SCRIPT),
])
def test_active_content_is_refused(data):
    assert refusal(read_apart, "check", data)[0] == 415
    assert "gömülü dosya" in refusal(read_apart, "check", data)[1]


def test_ordinary_and_protected_pdfs():
    for data in (pdf(), pdf_file()["file"][1], packed_pdf(b"[3 0 R/Fit]"), pdf(content=inflating(b" ", 101))):
        assert read_apart("check", data) is None
    lock = b"/Encrypt<</Filter/Standard/V 1/R 2/O(%s)/U(%s)/P -4>>/ID[(a)(a)]" % (b"o" * 32, b"u" * 32)
    assert "Şifreli PDF" in refusal(read_apart, "check", pdf(trailer=lock))[1]
    for broken in (b"%PDF-1.4\n%%EOF", b"%PDF-" + b"x" * 500 + b"%%EOF"):
        with pytest.raises((ValueError, HTTPException)):
            read_apart("check", broken)


def test_small_files_cannot_grow_without_limit():
    assert refusal(parse_exam, "a.pdf", pdf(content=inflating(b" ", 101))) == (
        413, "PDF açılınca çok büyüyor. Daha sade bir dosya yükleyin.")
    swollen = packed_pdf(SCRIPT + b" " * 101 * 1024 ** 2)
    assert len(swollen) < 200_000 and refusal(read_apart, "check", swollen)[0] == 413
    sheet = io.BytesIO()
    with ZipFile(sheet, "w", ZIP_DEFLATED) as archive:
        archive.writestr("xl/worksheets/sheet1.xml", b" " * 6 * 1024 ** 2)
    assert refusal(busy_hours, "a.xlsx", sheet.getvalue()) == (413, "Açılmış Excel dosyası çok büyük.")


@pytest.mark.asyncio
async def test_endless_file_is_ended_and_others_go_on(monkeypatch):
    monkeypatch.setattr(uploads, "SECONDS", 2)
    started, real = [], subprocess.Popen

    def spy(*args, **options):
        started.append((real(*args, **options), options["env"]))
        return started[-1][0]

    monkeypatch.setattr(subprocess, "Popen", spy)
    busy = pdf(content=inflating(b"0 0 m 1 1 l S\n", 6))
    assert len(busy) < 20_000
    begun = time.monotonic()
    work = [asyncio.create_task(asyncio.to_thread(refusal, parse_exam, "a.pdf", busy)) for _ in range(3)]
    longest = 0
    while not all(task.done() for task in work):
        tick = time.monotonic()
        await asyncio.sleep(0.01)
        longest = max(longest, time.monotonic() - tick)
    assert {task.result() for task in work} == {(422, "Dosya çok karmaşık, okunamadı. Daha sade bir dosya yükleyin.")}
    # Two at a time: the third waits for a place. Nothing keeps running afterwards.
    assert 4 <= time.monotonic() - begun < 9 and longest < 1
    assert all(process.poll() is not None for process, _ in started)
    assert all(env.keys() <= {"SYSTEMROOT", "TEMP", "TMP"} for _, env in started)  # No passwords or keys.
    assert read_apart("check", pdf()) is None


def test_weekly_program_formats():
    rows = [["Gün", "Başlangıç", "Bitiş"], [0, "9:00", "11:30"], [2, "13:00:00", "14:00"]]
    expected = [(0, "09:00", "11:30"), (2, "13:00", "14:00")]

    def read(name, data):
        return [(day, start.strftime("%H:%M"), end.strftime("%H:%M")) for day, start, end in busy_hours(name, data)]

    book = Workbook()
    for row in rows:
        book.active.append(row)
    book.create_sheet("Notlar").append(["="])
    output = io.BytesIO()
    book.save(output)
    assert read("program.xlsx", output.getvalue()) == expected

    old = struct.pack("<HHHH", 9, 4, 2, 16)  # The oldest .xls form: one sheet, plain records.
    for y, row in enumerate(rows):
        for x, cell in enumerate(row):
            value = struct.pack("<d", cell) if isinstance(cell, int) else bytes([len(cell.encode("cp1254"))]) + cell.encode("cp1254")
            old += struct.pack("<HHHH3x", 3 if isinstance(cell, int) else 4, 7 + len(value), y, x) + value
    codepage = struct.pack("<HHH", 0x42, 2, 1254)
    assert read("program.xls", old[:8] + codepage + old[8:] + struct.pack("<HH", 10, 0)) == expected
    for name, data in (("a.xls", b"x"), ("a.xlsx", b"x"), ("a.pdf", pdf())):
        assert refusal(busy_hours, name, data)[0] == 400


@asynccontextmanager
async def scanner(monkeypatch, answer=None):
    """A stand-in that speaks clamd's real protocol over TCP. It proves the connection, not virus detection."""
    seen = []

    async def serve(reader, writer):
        assert await reader.readexactly(10) == b"zINSTREAM\0"
        data = b""
        while size := int.from_bytes(await reader.readexactly(4)):
            data += await reader.readexactly(size)
        seen.append(data)
        writer.write(answer if answer is not None else
                     b"stream: Eicar-Test-Signature FOUND\0" if VIRUS in data else b"stream: OK\0")
        await writer.drain()
        writer.close()

    async with await asyncio.start_server(serve, "127.0.0.1", 0) as server:
        monkeypatch.setattr(settings, "FILE_SCANNER", "127.0.0.1:%d" % server.sockets[0].getsockname()[1])
        yield seen


async def task_of(ids, title="Ödev"):
    return {"payload": json.dumps(dict(title=title, description="Sayfa 4", due_date="2030-04-05T18:00:00+03:00",
                                       student_ids=[ids[2]]))}


@pytest.mark.asyncio
async def test_only_scanned_files_are_stored_and_opened(portal, pdf_store, monkeypatch):
    api, login, ids, conn = portal
    create = "/homeworks/with-attachment"
    infected = {"file": ("a.pdf", pdf(b"(%s)" % VIRUS), "application/pdf")}

    async def scanned():
        await scope(conn, (await api.get("/users/me")).json()["tenant_id"])
        rows = (await conn.execute(text("SELECT title, file_scanned_at IS NOT NULL FROM homeworks ORDER BY title"))).all()
        await scope(conn, None)
        return {title: done for title, done in rows}

    # Without a scanner the structure is checked, and nothing claims that the file was scanned.
    monkeypatch.setattr(settings, "FILE_SCANNER", "")
    assert (await api.get("/tenants/me/usage")).json()["scanned"] is False
    early = await api.post(create, data=await task_of(ids, "A"), files=pdf_file())
    wrong = await api.post(create, data=await task_of(ids, "B"), files=infected)
    assert early.status_code == wrong.status_code == 201 and await scanned() == {"A": False, "B": False}

    async with scanner(monkeypatch) as seen:
        assert (await api.get("/tenants/me/usage")).json()["scanned"] is True
        sent = pdf_file()
        assert (await api.post(create, data=await task_of(ids, "C"), files=sent)).status_code == 201
        assert seen == [sent["file"][1]]
        count = len(list(pdf_store.glob("*/*")))
        refused = await api.post(create, data=await task_of(ids, "D"), files=infected)
        assert refused.status_code == 422 and "zararlı içerik" in refused.json()["detail"]
        assert len(list(pdf_store.glob("*/*"))) == count and await scanned() == {"A": False, "B": False, "C": True}
        # Files from before the scanner are scanned at their first opening. An infected one never opens.
        for _ in range(2):
            assert (await api.get(f"/homeworks/{early.json()['id']}/attachment")).status_code == 200
            closed = await api.get(f"/homeworks/{wrong.json()['id']}/attachment")
            assert closed.status_code == 422 and VIRUS not in closed.content
        assert await scanned() == {"A": True, "B": False, "C": True} and len(seen) == 5
        for path, name, data in (("/users/students/import", "a.csv", VIRUS), ("/tenants/me/logo", "a.png", VIRUS),
                                 ("/availability/upload-document/" + ids[0], "a.xlsx", VIRUS)):
            send = api.put if "logo" in path else api.post
            assert "zararlı içerik" in (await send(path, files={"file": (name, data)})).json()["detail"], path


@pytest.mark.asyncio
@pytest.mark.parametrize("answer", [b"INSTREAM size limit exceeded. ERROR\0", b"stream: OK", b"\0", None])
async def test_a_silent_scanner_closes_the_door(portal, pdf_store, monkeypatch, answer):
    api, _, ids, _ = portal
    monkeypatch.setattr(settings, "FILE_SCANNER", "")
    early = await api.post("/homeworks/with-attachment", data=await task_of(ids), files=pdf_file())
    async with scanner(monkeypatch, answer):
        if answer is None:
            monkeypatch.setattr(settings, "FILE_SCANNER", "127.0.0.1:1")  # Nobody listens there.
        count = len(list(pdf_store.glob("*/*")))
        assert (await api.post("/homeworks/with-attachment", data=await task_of(ids), files=pdf_file())).status_code == 503
        assert len(list(pdf_store.glob("*/*"))) == count
        assert (await api.get(f"/homeworks/{early.json()['id']}/attachment")).status_code == 503


@pytest.mark.asyncio
async def test_institution_space_and_upload_count(portal, pdf_store, monkeypatch):
    api, _, ids, _ = portal
    monkeypatch.setattr(settings, "FILE_SCANNER", "")
    monkeypatch.setattr(settings, "STORAGE_LIMIT_MB", 1)
    assert (await api.post("/homeworks/with-attachment", data=await task_of(ids), files=pdf_file())).status_code == 201
    used = (await api.get("/tenants/me/usage")).json()
    assert used["limit"] == 1024 ** 2 and 0 < used["bytes"] < used["limit"]
    next(pdf_store.glob("*/*")).write_bytes(b"x" * 1024 ** 2)
    full = await api.post("/homeworks/with-attachment", data=await task_of(ids), files=pdf_file())
    assert full.status_code == 413 and "dosya alanı doldu" in full.json()["detail"]
    app.state.limiter.reset()
    tries = [(await api.post("/users/students/import", files={"file": ("a.csv", b"x")})).status_code for _ in range(21)]
    assert tries == [422] * 20 + [429]
