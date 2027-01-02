"""Calls to parents that somebody has to make, and what came out of each call."""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "e1a47d9c3b62"
down_revision = "d8f36b1c5e90"
branch_labels = None
depends_on = None

TENANT = "tenant_id = nullif(current_setting('app.current_tenant_id', true), '')::uuid"


def upgrade():
    op.create_table("call_tasks",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("student_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column("events", JSONB(), nullable=False),
        sa.Column("state", sa.String(9), nullable=False),
        sa.Column("due_on", sa.Date(), nullable=False),
        sa.Column("assignee_id", sa.Uuid()),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("kind IN ('absence')", name="ck_call_tasks_kind"),
        sa.CheckConstraint("state IN ('open', 'done', 'withdrawn') AND (state = 'open') = (closed_at IS NULL)", name="ck_call_tasks_state"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_call_tasks_tenant_id_id"),
        sa.ForeignKeyConstraint(["tenant_id", "student_id"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["tenant_id", "assignee_id"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"))
    op.create_index("uq_call_tasks_one", "call_tasks", ["tenant_id", "student_id", "kind"], unique=True, postgresql_where=sa.text("state <> 'done'"))
    op.create_index("ix_call_tasks_state", "call_tasks", ["tenant_id", "state", "due_on"])
    op.create_table("call_notes",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("task_id", sa.Uuid(), nullable=False),
        sa.Column("actor_id", sa.Uuid(), nullable=False),
        sa.Column("result", sa.String(7), nullable=False),
        sa.Column("text", sa.String(900)),
        sa.Column("next_on", sa.Date()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.clock_timestamp()),
        sa.CheckConstraint("result IN ('reached', 'missed')", name="ck_call_notes_result"),
        sa.ForeignKeyConstraint(["tenant_id", "task_id"], ["call_tasks.tenant_id", "call_tasks.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["tenant_id", "actor_id"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"))
    op.create_index("ix_call_notes_task", "call_notes", ["tenant_id", "task_id", "created_at"])
    for table in ("call_tasks", "call_notes"):
        op.execute(f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE public.{table} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY tenant_scope ON public.{table} USING ({TENANT}) WITH CHECK ({TENANT})")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON public.call_tasks TO dershane_app")
    # What was said on the phone is never rewritten. It is only erased together with the student.
    op.execute("REVOKE ALL ON public.call_notes FROM dershane_app")
    op.execute("GRANT SELECT, INSERT, DELETE ON public.call_notes TO dershane_app")


def downgrade():
    op.drop_table("call_notes")
    op.drop_table("call_tasks")
