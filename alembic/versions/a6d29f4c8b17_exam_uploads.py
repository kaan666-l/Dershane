"""Which file every exam result came from, and when a file was taken back."""
import sqlalchemy as sa
from alembic import op

revision = "a6d29f4c8b17"
down_revision = "f3c81e5b7a94"
branch_labels = None
depends_on = None

TENANT = "tenant_id = nullif(current_setting('app.current_tenant_id', true), '')::uuid"


def upgrade():
    op.create_table("exam_uploads",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("title", sa.String(100), nullable=False),
        sa.Column("exam_date", sa.Date(), nullable=False),
        sa.Column("file_name", sa.String(120)),
        sa.Column("students", sa.SmallInteger(), nullable=False),
        sa.Column("corrects", sa.Uuid()),
        sa.Column("actor_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.clock_timestamp()),
        sa.Column("withdrawn_at", sa.DateTime(timezone=True)),
        sa.Column("withdrawn_by", sa.Uuid()),
        sa.Column("reason", sa.String(300)),
        sa.CheckConstraint("students > 0", name="ck_exam_uploads_students"),
        sa.CheckConstraint("num_nonnulls(withdrawn_at, withdrawn_by, reason) IN (0, 3)", name="ck_exam_uploads_withdrawn"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_exam_uploads_tenant_id"),
        sa.UniqueConstraint("tenant_id", "corrects", name="uq_exam_uploads_corrects"),
        sa.ForeignKeyConstraint(["tenant_id", "corrects"], ["exam_uploads.tenant_id", "exam_uploads.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["tenant_id", "actor_id"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["tenant_id", "withdrawn_by"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"))
    op.execute("ALTER TABLE public.exam_uploads ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE public.exam_uploads FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY tenant_scope ON public.exam_uploads USING ({TENANT}) WITH CHECK ({TENANT})")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON public.exam_uploads TO dershane_app")
    # Results that were saved before this have no file. They stay as they are.
    op.add_column("practice_exams", sa.Column("upload_id", sa.Uuid()))
    op.create_foreign_key("fk_practice_exams_upload", "practice_exams", "exam_uploads",
                          ["tenant_id", "upload_id"], ["tenant_id", "id"], ondelete="RESTRICT")
    op.create_index("ix_practice_exams_upload", "practice_exams", ["tenant_id", "upload_id"])


def downgrade():
    op.drop_index("ix_practice_exams_upload", "practice_exams")
    op.drop_constraint("fk_practice_exams_upload", "practice_exams")
    op.drop_column("practice_exams", "upload_id")
    op.drop_table("exam_uploads")
