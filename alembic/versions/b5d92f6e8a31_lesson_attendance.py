"""Attendance of the weekly lessons, and the history of every corrected mark."""
import sqlalchemy as sa
from alembic import op

revision = "b5d92f6e8a31"
down_revision = "a4c81e5f7d20"
branch_labels = None
depends_on = None

TENANT = "tenant_id = nullif(current_setting('app.current_tenant_id', true), '')::uuid"
MARKS = "('present', 'late', 'absent', 'excused')"


def table(name, *columns):
    op.create_table(name,
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("student_id", sa.Uuid(), nullable=False),
        *columns,
        sa.ForeignKeyConstraint(["tenant_id", "student_id"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"))
    op.execute(f"ALTER TABLE public.{name} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE public.{name} FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY tenant_scope ON public.{name} USING ({TENANT}) WITH CHECK ({TENANT})")


def upgrade():
    # Lessons that exist today start to count as missing from today on, not for the weeks before this table.
    op.add_column("class_schedules", sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")))
    table("lesson_marks",
        sa.Column("lesson_id", sa.Uuid(), nullable=False),
        sa.Column("teacher_id", sa.Uuid(), nullable=False),
        sa.Column("classroom_id", sa.Uuid(), nullable=False),
        sa.Column("subject", sa.String(200), nullable=False),
        sa.Column("start_datetime", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_datetime", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(7), nullable=False),
        sa.Column("note", sa.String(500)),
        sa.CheckConstraint(f"status IN {MARKS}", name="ck_lesson_mark_status"),
        sa.ForeignKeyConstraint(["tenant_id", "teacher_id"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["tenant_id", "classroom_id"], ["classrooms.tenant_id", "classrooms.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("tenant_id", "lesson_id", "start_datetime", "student_id", name="uq_lesson_mark"))
    op.create_index("ix_lesson_marks_tenant_start", "lesson_marks", ["tenant_id", "start_datetime"])
    op.create_index("ix_lesson_marks_tenant_student", "lesson_marks", ["tenant_id", "student_id", "start_datetime"])
    table("attendance_corrections",
        sa.Column("kind", sa.String(6), nullable=False),
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("subject", sa.String(200), nullable=False),
        sa.Column("start_datetime", sa.DateTime(timezone=True), nullable=False),
        sa.Column("old_status", sa.String(7), nullable=False),
        sa.Column("new_status", sa.String(7), nullable=False),
        sa.Column("reason", sa.String(300)),
        sa.Column("actor_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("clock_timestamp()")),
        sa.CheckConstraint("kind IN ('lesson', 'study')", name="ck_correction_kind"),
        sa.CheckConstraint(f"old_status IN {MARKS} AND new_status IN {MARKS} AND old_status <> new_status", name="ck_correction_marks"),
        sa.ForeignKeyConstraint(["tenant_id", "actor_id"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"))
    op.create_index("ix_corrections_event", "attendance_corrections", ["tenant_id", "event_id", "student_id", "created_at"])
    op.create_index("ix_corrections_student", "attendance_corrections", ["tenant_id", "student_id"])
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON public.lesson_marks TO dershane_app")
    # A correction is never rewritten. It goes away only with the personal data of its student.
    op.execute("REVOKE ALL ON public.attendance_corrections FROM dershane_app")
    op.execute("GRANT SELECT, INSERT, DELETE ON public.attendance_corrections TO dershane_app")


def downgrade():
    op.drop_table("attendance_corrections")
    op.drop_table("lesson_marks")
    op.drop_column("class_schedules", "created_at")
