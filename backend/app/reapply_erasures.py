"""python -m backend.app.reapply_erasures < silinenler.jsonl

Run after an older backup is restored and before the site opens. Prints only numbers.
"""
import asyncio
import json
import sys
from uuid import UUID

from .database import AsyncSessionLocal, bind_tenant, engine
from .models import Tenant
from .services.erasure import reapply


async def main(lines):
    entries = sorted((json.loads(line) for line in lines if line.strip()), key=lambda entry: entry["at"])
    repeated = missing = 0
    for entry in entries:
        async with AsyncSessionLocal() as db:
            await bind_tenant(db, UUID(entry["tenant"]))
            if await db.get(Tenant, UUID(entry["tenant"])) is None:
                missing += 1
            else:
                repeated += await reapply(db, entry)
    await engine.dispose()
    print(f"Listede {len(entries)} silme var. {repeated} silme yeniden uygulandı, "
          f"{len(entries) - repeated - missing} silme zaten geçerliydi, {missing} kayıt bu yedekte olmayan kuruma ait.")


if __name__ == "__main__":
    asyncio.run(main(sys.stdin.read().splitlines()))
