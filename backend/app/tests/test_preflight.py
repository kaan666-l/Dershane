"""The database server is checked before the first schema change."""
import pytest
from alembic.util import CommandError
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from backend.app import database
from backend.app.core.preflight import require_extensions


@pytest.mark.asyncio
async def test_missing_extension_is_named_with_its_package():
    engine = create_async_engine(database.engine.url, poolclass=NullPool, hide_parameters=True)
    async with engine.connect() as connection:
        await connection.run_sync(require_extensions)
        assert not connection.in_transaction()  # An open transaction would leave the revisions uncommitted.
        with pytest.raises(CommandError) as error:
            await connection.run_sync(require_extensions, ("btree_gist", "olmayan_eklenti"))
    assert "olmayan_eklenti" in str(error.value) and "btree_gist" not in str(error.value)
    assert "contrib" in str(error.value)
