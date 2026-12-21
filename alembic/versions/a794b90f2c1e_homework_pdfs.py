"""Store private PDF references on existing RLS-protected homework rows."""

from alembic import op
import sqlalchemy as sa

revision = "a794b90f2c1e"
down_revision = "d621c30f842a"
branch_labels = None
depends_on = None

TABLES = ("homeworks", "homework_submissions")


def upgrade():
    for table in TABLES:
        op.add_column(table, sa.Column("file_id", sa.Uuid()))
        op.add_column(table, sa.Column("file_name", sa.String(160)))
        op.add_column(table, sa.Column("file_size", sa.Integer()))
    op.add_column("homework_submissions", sa.Column("submitted_at", sa.DateTime(timezone=True)))


def downgrade():
    op.drop_column("homework_submissions", "submitted_at")
    for table in TABLES:
        for column in ("file_size", "file_name", "file_id"):
            op.drop_column(table, column)
