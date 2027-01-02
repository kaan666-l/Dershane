"""What happens to an uploaded file before the application uses it: size, count, virus scan, reading apart.

A file that fails any step is refused and never written to disk. Nothing here reports a file as clean unless a
scanner really answered.
"""
import asyncio
import json
import logging
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from threading import BoundedSemaphore

from fastapi import HTTPException, UploadFile
from limits import RateLimitItemPerMinute

from ..core.config import settings
from ..core.throttle import hit
from .security_events import Refused

logger = logging.getLogger(__name__)
WORKER = Path(__file__).with_name("file_worker.py")
PER_MINUTE = RateLimitItemPerMinute(20)
SECONDS = 10
WAIT = 30
SCAN_SECONDS = 30
slots = BoundedSemaphore(2)


def read_apart(task, data, number=0):
    """Read an untrusted file in a separate process that ends after SECONDS. Call it from a worker thread.

    Two files are read at a time, so a slow one cannot occupy the server. ValueError means the file is broken.
    """
    if not slots.acquire(timeout=WAIT):
        raise HTTPException(503, "Şu anda başka dosyalar okunuyor. Biraz sonra yeniden deneyin.")
    try:
        done = subprocess.run(
            [sys.executable, "-I", str(WORKER), task, str(number)], input=data, capture_output=True, timeout=SECONDS,
            env={name: os.environ[name] for name in ("SYSTEMROOT", "TEMP", "TMP") if name in os.environ})
    except subprocess.TimeoutExpired:
        raise HTTPException(422, "Dosya çok karmaşık, okunamadı. Daha sade bir dosya yükleyin.") from None
    finally:
        slots.release()
    if done.returncode:
        raise ValueError("Dosya okunamadı.")
    answer = json.loads(done.stdout)
    if "refused" in answer:
        raise (Refused if len(answer["refused"]) == 3 else HTTPException)(*answer["refused"])
    return answer["result"]


async def ask_scanner(data):
    """Send the file to clamd over its INSTREAM protocol and return the answer."""
    host, _, port = settings.FILE_SCANNER.rpartition(":")
    reader, writer = await asyncio.open_connection(host, int(port))
    try:
        writer.write(b"zINSTREAM\0")
        for start in range(0, len(data), 1 << 16):
            part = data[start:start + (1 << 16)]
            writer.write(len(part).to_bytes(4) + part)
            await writer.drain()
        writer.write(bytes(4))
        await writer.drain()
        return (await reader.readuntil(b"\0"))[:-1].decode(errors="replace")
    finally:
        writer.close()


async def scan(data, found="file_infected"):
    """Return the time of a clean scan, or None when this installation has no scanner. Any doubt refuses the file."""
    if not settings.FILE_SCANNER:
        return None
    try:
        async with asyncio.timeout(SCAN_SECONDS):
            answer = await ask_scanner(data)
    except (OSError, TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError) as exc:
        logger.error("Dosya tarayıcısına ulaşılamadı. Hata sınıfı: %s", type(exc).__name__)
        answer = ""
    if answer == "stream: OK":
        return datetime.now(timezone.utc)
    if answer.endswith(" FOUND"):
        logger.warning("Zararlı dosya reddedildi.")
        raise Refused(422, "Dosyada zararlı içerik bulundu. Dosya kabul edilmedi.", found)
    if answer:
        logger.error("Dosya tarayıcısı taramayı tamamlamadı.")
    raise HTTPException(503, "Dosya şu anda taranamıyor. Biraz sonra yeniden deneyin.")


async def receive(db, user, file: UploadFile, limit):
    """Read and scan one upload. Returns the content and the time of the scan."""
    # The database connection goes back to the pool first. Waiting files must not hold up the other requests.
    await db.commit()
    if not await hit(PER_MINUTE, "uploads", str(user.id)):
        raise HTTPException(429, "Bir dakikada en fazla 20 dosya yükleyebilirsiniz. Biraz bekleyin.")
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, f"Dosya en fazla {limit // 1024 ** 2} MB olabilir.")
    return data, await scan(data)
