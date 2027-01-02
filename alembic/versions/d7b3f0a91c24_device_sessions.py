"""Name the device behind each sign-in, so one device can be signed out without the others."""
import sqlalchemy as sa
from alembic import op

revision = "d7b3f0a91c24"
down_revision = "c41f8a2d6e37"
branch_labels = None
depends_on = None


def upgrade():
    # The defaults fill existing rows while the column is added. An UPDATE would be limited by row security.
    op.add_column("account_grants", sa.Column("session_id", sa.Uuid(), nullable=False,
                                              server_default=sa.text("gen_random_uuid()")))
    op.add_column("account_grants", sa.Column("device", sa.String(60)))
    for name in ("created_at", "last_used_at"):
        op.add_column("account_grants", sa.Column(name, sa.DateTime(timezone=True), nullable=False,
                                                  server_default=sa.text("clock_timestamp()")))
    op.create_index("ix_grant_session", "account_grants", ["tenant_id", "session_id"])
    op.add_column("device_tokens", sa.Column("session_id", sa.Uuid()))


def downgrade():
    op.drop_column("device_tokens", "session_id")
    op.drop_index("ix_grant_session", "account_grants")
    for name in ("last_used_at", "created_at", "device", "session_id"):
        op.drop_column("account_grants", name)
