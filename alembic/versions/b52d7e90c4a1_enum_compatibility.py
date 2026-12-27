"""Add enum values and the users.phone width missing from the migration chain.

Existing installations may already have some or all of them; those are kept.
"""
from alembic import op

revision = "b52d7e90c4a1"
down_revision = "f39a512e80d4"
branch_labels = None
depends_on = None

VALUES = {
    "study_session_status": ("CONFIRMED", "ABSENT"),
    "notification_type_enum": ("HOMEWORK_ASSIGNED", "HOMEWORK_MISSING", "HOMEWORK_COMPLETED", "EXAM_RESULT"),
    "user_role": ("OGRENCI_KOCU",),
}


def upgrade():
    # PostgreSQL 12+ allows this in a transaction; the values are usable after commit.
    for enum, values in VALUES.items():
        for value in values:
            op.execute(f"ALTER TYPE public.{enum} ADD VALUE IF NOT EXISTS '{value}'")
    # Encrypted phone values exceed 20 characters. Only the original varchar(20)
    # is widened; a column that is already 255 or wider is left alone.
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM pg_catalog.pg_attribute
                WHERE attrelid = pg_catalog.to_regclass('public.users')
                  AND attname = 'phone'
                  AND NOT attisdropped
                  AND pg_catalog.format_type(atttypid, atttypmod) = 'character varying(20)'
            ) THEN
                ALTER TABLE public.users ALTER COLUMN phone TYPE varchar(255);
            END IF;
        END
        $$
    """)
    # If setup_runtime.sql ran before the first migration, its default privileges
    # also covered Alembic's own table. The runtime role must not access it.
    op.execute("REVOKE ALL ON public.alembic_version FROM dershane_app")


def downgrade():
    """Move only the revision marker; keep every schema and permission change.

    Enums: PostgreSQL cannot drop a single enum value, and values that existed
    before this revision, or rows using them, must survive.
    users.phone: stays varchar(255). Narrowing would fail on or truncate encrypted
    values, and the column may already have been this wide before the upgrade.
    alembic_version: the revoked runtime access is not granted back; the runtime
    role never needed it.
    Upgrading again is safe.
    """
