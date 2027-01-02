"""When each stored homework PDF passed the virus scan. Empty means it was never scanned."""
import sqlalchemy as sa
from alembic import op

revision = "b3c61f08a5d7"
down_revision = "a7d94e1b6c28"
branch_labels = None
depends_on = None


def upgrade():
    for table in ("homeworks", "homework_submissions"):
        op.add_column(table, sa.Column("file_scanned_at", sa.DateTime(timezone=True)))


def downgrade():
    for table in ("homeworks", "homework_submissions"):
        op.drop_column(table, "file_scanned_at")
