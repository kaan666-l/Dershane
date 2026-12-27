"""add device_tokens table

Revision ID: a66207349c22
Revises: cc25448e1caf
Create Date: 2026-09-15 13:15:24.194007

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a66207349c22'
down_revision: Union[str, Sequence[str], None] = 'cc25448e1caf'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Catalog form of the table created below: (name, type, not null, default).
COLUMNS = {
    ("id", "uuid", True, None),
    ("tenant_id", "uuid", True, None),
    ("user_id", "uuid", True, None),
    ("fcm_token", "character varying", True, None),
    ("created_at", "timestamp with time zone", False, None),
}
CONSTRAINTS = {
    ("PRIMARY KEY (id)",),
    ("FOREIGN KEY (tenant_id) REFERENCES tenants(id) ON DELETE CASCADE",),
    ("FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE",),
}
INDEXES = {
    ("CREATE UNIQUE INDEX ix_device_tokens_fcm_token ON public.device_tokens USING btree (fcm_token)", True),
}


def check_existing(bind) -> None:
    """Accept a table created outside Alembic only if it is identical."""
    def rows(sql):
        return {tuple(row) for row in bind.execute(sa.text(sql))}

    found = {
        "columns": rows("""
            SELECT a.attname::text, format_type(a.atttypid, a.atttypmod), a.attnotnull,
                   pg_get_expr(d.adbin, d.adrelid)
            FROM pg_attribute a
            LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
            WHERE a.attrelid = to_regclass('public.device_tokens') AND a.attnum > 0 AND NOT a.attisdropped
        """),
        "constraints": rows("""
            SELECT pg_get_constraintdef(oid) FROM pg_constraint
            WHERE conrelid = to_regclass('public.device_tokens') AND contype <> 'n'
        """),
        "indexes": rows("""
            SELECT pg_get_indexdef(indexrelid), indisvalid FROM pg_index
            WHERE indrelid = to_regclass('public.device_tokens') AND NOT indisprimary
        """),
    }
    expected = {"columns": COLUMNS, "constraints": CONSTRAINTS, "indexes": INDEXES}
    different = [part for part in expected if found[part] != expected[part]]
    if different:
        raise RuntimeError(
            "public.device_tokens already exists with a different structure "
            f"({', '.join(different)}). Reconcile it manually; nothing was changed."
        )


def upgrade() -> None:
    """Upgrade schema."""
    bind = op.get_bind()
    if bind.scalar(sa.text("SELECT to_regclass('public.device_tokens') IS NOT NULL")):
        check_existing(bind)
        return
    op.create_table('device_tokens',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('tenant_id', sa.UUID(), nullable=False),
    sa.Column('user_id', sa.UUID(), nullable=False),
    sa.Column('fcm_token', sa.String(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_device_tokens_fcm_token'), 'device_tokens', ['fcm_token'], unique=True)


def downgrade() -> None:
    """Keep the table: it may predate this revision and hold registered devices.

    A later upgrade verifies the retained table instead of recreating it.
    """
