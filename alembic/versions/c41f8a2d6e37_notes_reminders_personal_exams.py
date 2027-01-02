"""Teacher notes approved by the manager, one-time installment reminders and personal exams."""
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from alembic import op

revision = "c41f8a2d6e37"
down_revision = "b52d7e90c4a1"
branch_labels = None
depends_on = None

TABLES = ("teacher_notes", "teacher_note_recipients", "installment_reminders", "personal_exams")
TENANT = "tenant_id = nullif(current_setting('app.current_tenant_id', true), '')::uuid"


def tenant_column(**options):
    return sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, **options)


def moment(name, **options):
    return sa.Column(name, sa.DateTime(timezone=True), **options)


def user_key(column):
    return sa.ForeignKeyConstraint(["tenant_id", column], ["users.tenant_id", "users.id"])


def upgrade():
    # Reminders refer to installments through the tenant.
    op.create_unique_constraint("uq_installments_tenant_id_id", "installments", ["tenant_id", "id"])
    op.create_table("teacher_notes",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column("teacher_id", sa.Uuid(), nullable=False),
        sa.Column("student_id", sa.Uuid(), nullable=False),
        sa.Column("class_name", sa.String(100)),
        sa.Column("tags", JSONB(), nullable=False),
        sa.Column("body", sa.String(500), nullable=False),
        sa.Column("status", sa.String(8), nullable=False, server_default="pending"),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("reason", sa.String(500)),
        moment("submitted_at", nullable=False, server_default=sa.text("clock_timestamp()")),
        sa.Column("decided_by", sa.Uuid()),
        moment("decided_at"),
        user_key("teacher_id"), user_key("student_id"), user_key("decided_by"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_teacher_notes_tenant_id_id"),
        sa.CheckConstraint("char_length(btrim(body)) BETWEEN 1 AND 500", name="ck_teacher_notes_body"),
        sa.CheckConstraint("status IN ('pending', 'approved', 'revision')", name="ck_teacher_notes_status"),
        sa.CheckConstraint("status = 'pending' OR (decided_by IS NOT NULL AND decided_at IS NOT NULL)",
                           name="ck_teacher_notes_decision"),
        sa.CheckConstraint("status <> 'revision' OR reason IS NOT NULL", name="ck_teacher_notes_reason"),
    )
    op.create_index("ix_teacher_notes_queue", "teacher_notes", ["tenant_id", "status", "submitted_at"])
    op.create_table("teacher_note_recipients",
        tenant_column(primary_key=True),
        sa.Column("note_id", sa.Uuid(), primary_key=True),
        sa.Column("parent_id", sa.Uuid(), primary_key=True),
        moment("read_at"),
        moment("thanked_at"),
        sa.Column("study_session_id", sa.Uuid()),
        sa.ForeignKeyConstraint(["tenant_id", "note_id"], ["teacher_notes.tenant_id", "teacher_notes.id"],
                                ondelete="CASCADE"),
        user_key("parent_id"),
        sa.ForeignKeyConstraint(["tenant_id", "study_session_id"], ["study_sessions.tenant_id", "study_sessions.id"]),
    )
    op.create_table("installment_reminders",
        tenant_column(primary_key=True),
        sa.Column("installment_id", sa.Uuid(), primary_key=True),
        sa.Column("user_id", sa.Uuid(), primary_key=True),
        sa.Column("stage", sa.String(8), primary_key=True),
        moment("created_at", nullable=False, server_default=sa.text("clock_timestamp()")),
        sa.ForeignKeyConstraint(["tenant_id", "installment_id"], ["installments.tenant_id", "installments.id"],
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tenant_id", "user_id"], ["users.tenant_id", "users.id"], ondelete="CASCADE"),
        sa.CheckConstraint("stage IN ('upcoming', 'due', 'overdue')", name="ck_installment_reminders_stage"),
    )
    op.create_table("personal_exams",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column("student_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(100), nullable=False),
        sa.Column("exam_date", sa.Date(), nullable=False),
        sa.Column("divisor", sa.SmallInteger(), nullable=False, server_default="4"),
        sa.Column("topics", JSONB(), nullable=False),
        moment("created_at", server_default=sa.text("clock_timestamp()")),
        user_key("student_id"),
        sa.UniqueConstraint("tenant_id", "student_id", "exam_date", "title", name="uq_personal_exams_student_exam"),
        sa.CheckConstraint("divisor IN (3, 4)", name="ck_personal_exams_divisor"),
    )
    for table in ("teacher_notes", "personal_exams"):
        op.create_index(f"ix_{table}_tenant_id", table, ["tenant_id"])
    for table in TABLES:
        op.execute(f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE public.{table} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY tenant_scope ON public.{table} USING ({TENANT}) WITH CHECK ({TENANT})")
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON public.{table} TO dershane_app")


def downgrade():
    for table in ("personal_exams", "installment_reminders", "teacher_note_recipients", "teacher_notes"):
        op.drop_table(table)
    op.drop_constraint("uq_installments_tenant_id_id", "installments", type_="unique")
