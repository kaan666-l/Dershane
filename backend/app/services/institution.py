"""Private branding and manager-only institution statistics."""
import re
from io import BytesIO
from uuid import uuid4

from fastapi import HTTPException
from fastapi.concurrency import run_in_threadpool
from PIL import Image
from sqlalchemy import func, select

from ..finance.models import Contract
from ..models import User, UserRole
from ..models.etut import StudySession
from ..models.homework import Homework
from . import homework_files

LOGO_LIMIT = 2 * 1024 * 1024
FORMATS = {"png": "PNG", "jpeg": "JPEG", "jpg": "JPEG", "webp": "WEBP"}


def logo_key(tenant):
    value = tenant.logo_url or ""
    return value if re.fullmatch(r"[a-f0-9]{32}\.(png|jpeg|jpg|webp)", value) else None


def logo_dir(tenant):
    return homework_files.ROOT / tenant.id.hex / "logos"


def validate_logo(data, name, mime):
    ext = name.rpartition(".")[2].lower()
    expected = FORMATS.get(ext)
    if not expected or not re.fullmatch(r"[^/\\:]+\.[a-zA-Z]+", name) or mime != "image/" + expected.lower():
        raise HTTPException(415, "Yalnız PNG, JPEG ve WebP görselleri yükleyin.")
    signatures = {"JPEG": b"\xff\xd8\xff", "PNG": b"\x89PNG\r\n\x1a\n", "WEBP": b"RIFF"}
    try:
        if not data.startswith(signatures[expected]) or (ext == "webp" and data[8:12] != b"WEBP"):
            raise ValueError
        with Image.open(BytesIO(data), formats=[expected]) as image:
            if image.width * image.height > 8_000_000 or getattr(image, "is_animated", False):
                raise ValueError
            image.verify()
        with Image.open(BytesIO(data), formats=[expected]) as image:
            image.load()
            output = BytesIO()
            image.save(output, format=expected)
    except (ValueError, OSError, SyntaxError, Image.DecompressionBombError):
        raise HTTPException(415, "Görsel bozuk, hareketli veya çok büyük. Başka bir logo seçin.") from None
    if output.tell() > LOGO_LIMIT:
        raise HTTPException(413, "İşlenen logo 2 MB sınırını aşıyor.")
    return uuid4().hex + "." + ext, output.getvalue()


async def change_logo(db, tenant, file):
    folder = logo_dir(tenant)
    old = logo_key(tenant)
    key = None
    if file:
        data = await file.read(LOGO_LIMIT + 1)
        if len(data) > LOGO_LIMIT:
            raise HTTPException(413, "Logo en fazla 2 MB olabilir.")
        key, data = await run_in_threadpool(validate_logo, data, file.filename or "", file.content_type)
        try:
            await run_in_threadpool(homework_files._save, folder / key, data)
        except OSError:
            raise HTTPException(503, "Logo kaydedilemedi. Yeniden deneyin.") from None
    tenant.logo_url = key
    try:
        await db.commit()
    except Exception:
        if key:
            await run_in_threadpool(homework_files._remove, folder / key)
        raise
    if old:
        await run_in_threadpool(homework_files._remove, folder / old)
    return {"logo": key}


def storage_totals(tenant_id):
    directory = homework_files.ROOT / tenant_id.hex
    sizes = [p.stat().st_size for p in directory.rglob("*") if not p.is_symlink() and p.is_file()]
    return {"files": len(sizes), "bytes": sum(sizes)}


async def usage(db, tenant_id):
    async def count(model, *filters):
        return await db.scalar(select(func.count()).select_from(model).where(
            model.tenant_id == tenant_id, model.is_deleted.is_(False), *filters))

    return {
        "students": await count(User, User.is_active.is_(True), User.role == UserRole.OGRENCI),
        "staff": await count(User, User.is_active.is_(True), User.role.notin_([UserRole.OGRENCI, UserRole.VELI])),
        "contracts": await count(Contract),
        "homeworks": await count(Homework),
        "sessions": await count(StudySession),
        **await run_in_threadpool(storage_totals, tenant_id),
    }
