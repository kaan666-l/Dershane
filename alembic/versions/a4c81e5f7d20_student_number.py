"""The number an institution gives its student. It tells namesakes apart and is never used twice."""
import sqlalchemy as sa
from alembic import op

revision = "a4c81e5f7d20"
down_revision = "f3d96a1e7b28"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("student_profiles", sa.Column("student_number", sa.String(20)))
    op.create_unique_constraint("uq_student_profiles_tenant_number", "student_profiles", ["tenant_id", "student_number"])


def downgrade():
    op.drop_constraint("uq_student_profiles_tenant_number", "student_profiles")
    op.drop_column("student_profiles", "student_number")
