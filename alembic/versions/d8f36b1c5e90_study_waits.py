"""A line of students for a taken study hour, and the offer that is made when the hour becomes free."""
import sqlalchemy as sa
from alembic import op

revision = "d8f36b1c5e90"
down_revision = "c9e25d7a4b63"
branch_labels = None
depends_on = None

TENANT = "tenant_id = nullif(current_setting('app.current_tenant_id', true), '')::uuid"


def upgrade():
    op.create_table("study_waits",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("position", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("student_id", sa.Uuid(), nullable=False),
        sa.Column("teacher_id", sa.Uuid(), nullable=False),
        sa.Column("subject", sa.String(200), nullable=False),
        sa.Column("start_datetime", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_datetime", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("offered_until", sa.DateTime(timezone=True)),
        sa.Column("outcome", sa.String(8)),
        sa.CheckConstraint("start_datetime < end_datetime", name="ck_study_waits_hour"),
        sa.CheckConstraint("outcome IN ('taken', 'left', 'missed', 'passed')", name="ck_study_waits_outcome"),
        sa.ForeignKeyConstraint(["tenant_id", "student_id"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["tenant_id", "teacher_id"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"))
    op.create_index("uq_study_waits_once", "study_waits", ["tenant_id", "student_id", "teacher_id", "start_datetime"], unique=True,
                    postgresql_where=sa.text("outcome IS NULL"))
    op.create_index("ix_study_waits_teacher", "study_waits", ["tenant_id", "teacher_id", "start_datetime"], postgresql_where=sa.text("outcome IS NULL"))
    op.execute("ALTER TABLE public.study_waits ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE public.study_waits FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY tenant_scope ON public.study_waits USING ({TENANT}) WITH CHECK ({TENANT})")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON public.study_waits TO dershane_app")


def downgrade():
    op.drop_table("study_waits")
