"""Private, immutable PDFs of homework and of student papers. Only database rows refer to their storage IDs."""
import logging
import os
import re
from datetime import datetime
from pathlib import Path
from typing import NamedTuple
from uuid import uuid4

from fastapi import HTTPException, UploadFile
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

from ..core.config import settings
from ..models.homework import HomeworkFile
from .uploads import read_apart, receive, scan

ROOT = Path.home() / ".dershane" / "private_uploads"
MAX_SIZE = 10 * 1024 * 1024


def _remove(path):
    try:
        path.unlink(missing_ok=True)
    except OSError:
        logging.getLogger(__name__).warning("Eski dosya temizlenemedi.")


def _save(path, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    output = path.open("xb")
    try:
        with output:
            os.chmod(path, 0o600)
            output.write(data)
    except OSError:
        _remove(path)
        raise


def storage_totals(tenant_id):
    sizes = [p.stat().st_size for p in (ROOT / tenant_id.hex).rglob("*") if not p.is_symlink() and p.is_file()]
    return {"files": len(sizes), "bytes": sum(sizes)}


class Pdf(NamedTuple):
    """A PDF that passed every check. Only such a file can be stored."""
    name: str
    data: bytes
    scanned_at: datetime | None


async def receive_pdf(db, user, file: UploadFile) -> Pdf:
    """Check the file before any homework row is locked. This ends the open transaction."""
    name = (file.filename or "").strip()
    if not re.fullmatch(r"[\w-][\w .()-]{0,155}\.pdf", name, re.I) or ".." in name:
        raise HTTPException(400, "Geçerli bir PDF adı kullanın. Dosya yolu eklemeyin.")
    if file.content_type != "application/pdf":
        raise HTTPException(415, "Yalnızca PDF dosyası yüklenebilir.")
    data, scanned_at = await receive(db, user, file, MAX_SIZE)
    broken = HTTPException(415, "PDF içeriği geçersiz veya eksik.")
    if not data.startswith(b"%PDF-") or b"%%EOF" not in data[-1024:]:
        raise broken
    try:
        await run_in_threadpool(read_apart, "check", data)
    except ValueError:
        raise broken from None
    stored = await run_in_threadpool(storage_totals, user.tenant_id)
    if stored["bytes"] + len(data) > settings.STORAGE_LIMIT_MB * 1024 ** 2:
        raise HTTPException(413, "Kurumun dosya alanı doldu. Müdürünüze bildirin, eski ödev dosyaları silinince yer açılır.")
    return Pdf(name, data, scanned_at)


async def commit_file(db, row: HomeworkFile, pdf: Pdf | None):
    directory = ROOT / row.tenant_id.hex
    previous = directory / row.file_id.hex if row.file_id else None
    if pdf is None:
        row.file_id = row.file_name = row.file_size = row.file_scanned_at = None
    else:
        row.file_id, row.file_name, row.file_size = uuid4(), pdf.name, len(pdf.data)
        row.file_scanned_at = pdf.scanned_at
        try:
            new_path = directory / row.file_id.hex
            await run_in_threadpool(_save, new_path, pdf.data)
        except OSError:
            raise HTTPException(503, "PDF saklanamadı. Lütfen tekrar deneyin.") from None
    try:
        await db.commit()
    except Exception:
        if pdf is not None:
            await run_in_threadpool(_remove, new_path)
        raise
    if previous:
        await run_in_threadpool(_remove, previous)


async def download(db, row: HomeworkFile):
    if not row.file_id:
        raise HTTPException(404, "PDF bulunamadı.")
    path = ROOT / row.tenant_id.hex / row.file_id.hex
    if not path.is_file():
        raise HTTPException(404, "PDF bulunamadı.")
    if settings.FILE_SCANNER and not row.file_scanned_at:
        # Stored before the scanner was set up. It stays closed until a scan succeeds.
        row.file_scanned_at = await scan(await run_in_threadpool(path.read_bytes), "stored_infected")
        await db.commit()
    return FileResponse(path, media_type="application/pdf", filename=row.file_name, headers={
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
    })
