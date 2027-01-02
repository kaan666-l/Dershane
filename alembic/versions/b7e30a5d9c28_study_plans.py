"""Work that a coach or teacher approved for a topic the student keeps getting wrong."""
import sqlalchemy as sa
from alembic import op

revision = "b7e30a5d9c28"
down_revision = "a6d29f4c8b17"
branch_labels = None
depends_on = None

TENANT = "tenant_id = nullif(current_setting('app.current_tenant_id', true), '')::uuid"


def upgrade():
    op.create_table("study_plans",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("student_id", sa.Uuid(), nullable=False),
        sa.Column("topic", sa.String(200), nullable=False),
        sa.Column("topic_key", sa.Text(), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("note", sa.String(500), nullable=False, server_default=""),
        sa.Column("homework_id", sa.Uuid(), sa.ForeignKey("homeworks.id", ondelete="SET NULL")),
        sa.Column("actor_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.clock_timestamp()),
        sa.Column("closed_at", sa.DateTime(timezone=True)),
        sa.Column("closed_by", sa.Uuid()),
        sa.Column("outcome", sa.String(10)),
        sa.CheckConstraint("kind = 'homework' OR (kind = 'study' AND homework_id IS NULL)", name="ck_study_plans_kind"),
        sa.CheckConstraint("outcome IN ('done', 'dropped')", name="ck_study_plans_outcome"),
        sa.CheckConstraint("num_nonnulls(closed_at, closed_by, outcome) IN (0, 3)", name="ck_study_plans_closed"),
        sa.ForeignKeyConstraint(["tenant_id", "student_id"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["tenant_id", "actor_id"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["tenant_id", "closed_by"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"))
    op.create_index("uq_study_plans_open", "study_plans", ["tenant_id", "student_id", "topic_key"], unique=True,
                    postgresql_where=sa.text("closed_at IS NULL"))
    op.create_index("ix_study_plans_student", "study_plans", ["tenant_id", "student_id"])
    op.execute("ALTER TABLE public.study_plans ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE public.study_plans FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY tenant_scope ON public.study_plans USING ({TENANT}) WITH CHECK ({TENANT})")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON public.study_plans TO dershane_app")


def downgrade():
    op.drop_table("study_plans")
