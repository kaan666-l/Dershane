"""Invalidate earlier sessions without changing student history."""
from alembic import op
import sqlalchemy as sa

revision = "afe181cc40b7"
down_revision = "ce317bb32591"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("session_version", sa.Integer(), nullable=False, server_default="0"))


def downgrade():
    op.drop_column("users", "session_version")
