"""Keep attendance details separate from booking notes."""
from alembic import op
import sqlalchemy as sa

revision = "8ac2fb431be9"
down_revision = "f55c85dad63d"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("study_sessions", sa.Column("attendance_status", sa.String(7)))
    op.add_column("study_sessions", sa.Column("attendance_note", sa.String(500)))
    op.create_check_constraint(
        "ck_study_attendance", "study_sessions",
        "attendance_status IN ('present', 'late', 'absent', 'excused')",
    )


def downgrade():
    op.drop_constraint("ck_study_attendance", "study_sessions", type_="check")
    op.drop_column("study_sessions", "attendance_note")
    op.drop_column("study_sessions", "attendance_status")
