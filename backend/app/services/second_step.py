"""Second sign-in step: RFC 6238 codes from an authenticator app, or one-use recovery codes."""
import hmac
from base64 import b32decode, b32encode
from secrets import choice, token_bytes
from time import time
from urllib.parse import quote

import segno
from fastapi import HTTPException
from limits import RateLimitItemPerHour, RateLimitItemPerMinute
from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.config import settings
from ..core.throttle import limiter
from ..models import SecondFactor, User, UserRole

STEP = 30
RECOVERY_COUNT = 10
LETTERS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # Without I, O, 0 and 1, which look alike on paper.
WRONG = "Doğrulama kodu hatalı veya daha önce kullanılmış. Yeni kodu bekleyip tekrar deneyin."


def enabled():
    """SQL condition: the selected user finished the setup."""
    return exists().where(SecondFactor.tenant_id == User.tenant_id, SecondFactor.user_id == User.id,
                          SecondFactor.confirmed_at.is_not(None)).correlate(User)


def missing(user: User, required: bool | None, ready: bool) -> bool:
    """An institution can require the step for managers. They reach the whole institution and its finances."""
    return bool(required) and user.role == UserRole.MUDUR and not ready


def code_at(secret: str, step: int) -> str:
    digest = hmac.digest(b32decode(secret), step.to_bytes(8, "big"), "sha1")
    start = digest[-1] & 15
    return f"{(int.from_bytes(digest[start:start + 4], 'big') & 0x7fffffff) % 1_000_000:06d}"


def recovery_digest(user: User, code: str) -> bytes:
    return hmac.digest(settings.HMAC_INDEX_KEY.encode(), f"recovery:{user.tenant_id}:{user.id}:{code}".encode(), "sha256")


def new_recovery_codes(user: User, factor: SecondFactor) -> list[str]:
    """Replace every recovery code. The plain codes exist only in this answer."""
    codes = ["".join(choice(LETTERS) for _ in range(10)) for _ in range(RECOVERY_COUNT)]
    factor.recovery = [recovery_digest(user, code) for code in codes]
    return [code[:5] + "-" + code[5:] for code in codes]


def limit(user: User):
    """A six-digit code must not be guessable, even by someone who knows the password."""
    for item in (RateLimitItemPerMinute(10), RateLimitItemPerHour(20)):
        if not limiter.limiter.hit(item, "second-step", str(user.id)):
            raise HTTPException(429, "Çok fazla deneme yapıldı. Bir süre bekleyip tekrar deneyin.")


async def factor_of(db: AsyncSession, user: User) -> SecondFactor | None:
    """The row stays locked until the request ends, so two requests cannot use the same code."""
    return await db.scalar(select(SecondFactor).where(
        SecondFactor.tenant_id == user.tenant_id, SecondFactor.user_id == user.id,
    ).with_for_update().execution_options(populate_existing=True))


def accept(user: User, factor: SecondFactor, code: str, *, recovery=True) -> bool:
    """Check a code and use it up."""
    code = "".join(code.split()).replace("-", "").upper()
    now = int(time()) // STEP
    for step in (now - 1, now, now + 1):  # Phone clocks drift a little.
        if step > factor.last_step and hmac.compare_digest(code_at(factor.secret, step).encode(), code.encode()):
            factor.last_step = step
            return True
    digest = recovery_digest(user, code)
    if recovery and digest in factor.recovery:
        factor.recovery = [item for item in factor.recovery if item != digest]
        return True
    return False


async def begin(db: AsyncSession, user: User, institution: str) -> dict:
    """Keep a new key. It does not affect signing in until the first code proves that the app has it."""
    factor = await factor_of(db, user)
    if factor and factor.confirmed_at:
        raise HTTPException(409, "İki adımlı doğrulama zaten açık.")
    secret = b32encode(token_bytes(20)).decode()
    if factor:
        factor.secret, factor.last_step = secret, 0
    else:
        db.add(SecondFactor(tenant_id=user.tenant_id, user_id=user.id, secret=secret))
    issuer = quote(institution.replace(":", " "))
    address = f"otpauth://totp/{issuer}:{quote(user.email)}?secret={secret}&issuer={issuer}"
    rows = [bytes(row) for row in segno.make(address, error="m", micro=False).matrix]
    return {
        "key": " ".join(secret[at:at + 4] for at in range(0, len(secret), 4)), "address": address, "size": len(rows),
        "drawing": "".join(f"M{x} {y}h1v1h-1z" for y, row in enumerate(rows) for x, dark in enumerate(row) if dark),
    }
