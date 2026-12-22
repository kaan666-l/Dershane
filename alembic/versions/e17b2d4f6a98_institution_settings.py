"""Institution preferences, historical scoring and actor roles."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "e17b2d4f6a98"
down_revision = "d33904af66d1"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("tenants", sa.Column("preferences", JSONB(), nullable=False, server_default="{}"))
    op.add_column("practice_exams", sa.Column("divisor", sa.SmallInteger(), nullable=False, server_default="4"))
    op.create_check_constraint("ck_practice_divisor", "practice_exams", "divisor IN (3, 4)")
    op.add_column("audit_logs", sa.Column("actor_role", sa.String(32)))
    for table in ("tenants", "practice_exams", "audit_logs"):
        op.execute(f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE public.{table} FORCE ROW LEVEL SECURITY")
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON public.{table} TO dershane_app")


def downgrade():
    op.drop_column("audit_logs", "actor_role")
    op.drop_constraint("ck_practice_divisor", "practice_exams", type_="check")
    op.drop_column("practice_exams", "divisor")
    op.drop_column("tenants", "preferences")
