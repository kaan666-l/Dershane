"""The steps of a student's registration and departure, and who did each of them."""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "c6e03a7f9b42"
down_revision = "b5d92f6e8a31"
branch_labels = None
depends_on = None

TENANT = "tenant_id = nullif(current_setting('app.current_tenant_id', true), '')::uuid"


def upgrade():
    op.create_table("enrolment_files",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("student_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(5), nullable=False),
        sa.Column("on_date", sa.Date(), nullable=False),
        sa.Column("steps", JSONB(), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("clock_timestamp()")),
        sa.CheckConstraint("kind IN ('join', 'leave')", name="ck_enrolment_kind"),
        sa.CheckConstraint("jsonb_typeof(steps) = 'array' AND jsonb_array_length(steps) > 0", name="ck_enrolment_steps"),
        sa.ForeignKeyConstraint(["tenant_id", "student_id"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["tenant_id", "created_by"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"))
    op.create_index("uq_enrolment_open", "enrolment_files", ["tenant_id", "student_id", "kind"], unique=True,
                    postgresql_where=sa.text("finished_at IS NULL"))
    op.create_index("ix_enrolment_student", "enrolment_files", ["tenant_id", "student_id", "created_at"])
    op.execute("ALTER TABLE public.enrolment_files ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE public.enrolment_files FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY tenant_scope ON public.enrolment_files USING ({TENANT}) WITH CHECK ({TENANT})")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON public.enrolment_files TO dershane_app")


def downgrade():
    op.drop_table("enrolment_files")
