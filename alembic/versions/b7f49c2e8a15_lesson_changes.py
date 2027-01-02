"""One hour of a weekly lesson that is given by someone else, at another time, or not at all."""
import sqlalchemy as sa
from alembic import op

revision = "b7f49c2e8a15"
down_revision = "a3e67b9d4f21"
branch_labels = None
depends_on = None

TENANT = "tenant_id = nullif(current_setting('app.current_tenant_id', true), '')::uuid"


def upgrade():
    op.create_unique_constraint("uq_class_schedules_tenant_id_id", "class_schedules", ["tenant_id", "id"])
    op.create_table("lesson_changes",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("lesson_id", sa.Uuid(), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("teacher_id", sa.Uuid()),
        sa.Column("start_datetime", sa.DateTime(timezone=True)),
        sa.Column("end_datetime", sa.DateTime(timezone=True)),
        sa.Column("actor_id", sa.Uuid(), nullable=False),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "lesson_id", "day", name="uq_lesson_changes_hour"),
        sa.CheckConstraint("num_nulls(teacher_id, start_datetime, end_datetime) IN (0, 3) AND (start_datetime IS NULL OR start_datetime < end_datetime)",
                           name="ck_lesson_changes_hour"),
        sa.ForeignKeyConstraint(["tenant_id", "lesson_id"], ["class_schedules.tenant_id", "class_schedules.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tenant_id", "teacher_id"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["tenant_id", "actor_id"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"))
    op.create_index("ix_lesson_changes_day", "lesson_changes", ["tenant_id", "day"])
    op.create_index("ix_lesson_changes_start", "lesson_changes", ["tenant_id", "start_datetime"])
    op.execute("ALTER TABLE public.lesson_changes ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE public.lesson_changes FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY tenant_scope ON public.lesson_changes USING ({TENANT}) WITH CHECK ({TENANT})")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON public.lesson_changes TO dershane_app")


def downgrade():
    op.drop_table("lesson_changes")
    op.drop_constraint("uq_class_schedules_tenant_id_id", "class_schedules")
