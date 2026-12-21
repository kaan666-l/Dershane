"""Private, immutable homework PDFs. Only database rows refer to their storage IDs."""
import logging
import os
import re
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException, UploadFile
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

from ..models.homework import HomeworkFile

ROOT = Path.home() / ".dershane" / "private_uploads"
MAX_SIZE = 10 * 1024 * 1024


def _remove(path):
    try:
        path.unlink(missing_ok=True)
    except OSError:
        logging.getLogger(__name__).warning("Eski ödev dosyası temizlenemedi.")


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


async def commit_file(db, row: HomeworkFile, file: UploadFile | None):
    directory = ROOT / row.tenant_id.hex
    previous = directory / row.file_id.hex if row.file_id else None
    if file is None:
        row.file_id = row.file_name = row.file_size = None
    else:
        name = (file.filename or "").strip()
        if not re.fullmatch(r"[\w-][\w .()-]{0,155}\.pdf", name, re.I) or ".." in name:
            raise HTTPException(400, "Geçerli bir PDF adı kullanın. Dosya yolu eklemeyin.")
        if file.content_type != "application/pdf":
            raise HTTPException(415, "Yalnızca PDF dosyası yüklenebilir.")
        data = await file.read(MAX_SIZE + 1)
        if len(data) > MAX_SIZE:
            raise HTTPException(413, "PDF en fazla 10 MB olabilir.")
        if not data.startswith(b"%PDF-") or b"%%EOF" not in data[-1024:]:
            raise HTTPException(415, "PDF içeriği geçersiz veya eksik.")
        row.file_id, row.file_name, row.file_size = uuid4(), name, len(data)
        try:
            new_path = directory / row.file_id.hex
            await run_in_threadpool(_save, new_path, data)
        except OSError:
            raise HTTPException(503, "PDF saklanamadı. Lütfen tekrar deneyin.") from None
    try:
        await db.commit()
    except Exception:
        if file is not None:
            await run_in_threadpool(_remove, new_path)
        raise
    if previous:
        await run_in_threadpool(_remove, previous)


def download(row: HomeworkFile):
    if not row.file_id:
        raise HTTPException(404, "PDF bulunamadı.")
    path = ROOT / row.tenant_id.hex / row.file_id.hex
    if not path.is_file():
        raise HTTPException(404, "PDF bulunamadı.")
    return FileResponse(path, media_type="application/pdf", filename=row.file_name, headers={
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
    })
