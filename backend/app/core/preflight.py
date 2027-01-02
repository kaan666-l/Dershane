"""Checks the PostgreSQL server before Alembic changes the schema."""
from alembic.util import CommandError
from sqlalchemy import text


def require_extensions(connection, names=("btree_gist",)):
    """Some packages ship btree_gist separately. Without this check the upgrade stops with a raw SQL error."""
    found = set(connection.scalars(
        text("SELECT name FROM pg_available_extensions WHERE name = ANY(:names)"), {"names": list(names)}))
    connection.rollback()  # Alembic does not commit when it is handed an open transaction.
    missing = [name for name in names if name not in found]
    if missing:
        raise CommandError(
            f"PostgreSQL sunucusunda gerekli eklenti yok: {', '.join(missing)}. Veritabanı sunucusuna PostgreSQL "
            "sürümünüzün contrib paketini kurun (örnek: postgresql17-contrib) ve komutu yineleyin. Şema değiştirilmedi.")
