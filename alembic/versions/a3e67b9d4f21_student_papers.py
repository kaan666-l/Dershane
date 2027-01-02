"""Papers that students hand in, by kind and term, with an optional scan."""
import sqlalchemy as sa
from alembic import op

revision = "a3e67b9d4f21"
down_revision = "f5b81d3a6c94"
branch_labels = None
depends_on = None

TENANT = "tenant_id = nullif(current_setting('app.current_tenant_id', true), '')::uuid"


def upgrade():
    op.create_table("student_papers",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("student_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column("title", sa.String(100), nullable=False),
        sa.Column("term", sa.String(20), nullable=False),
        sa.Column("state", sa.String(8), nullable=False),
        sa.Column("actor_id", sa.Uuid(), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("file_id", sa.Uuid()),
        sa.Column("file_name", sa.String(160)),
        sa.Column("file_size", sa.Integer()),
        sa.Column("file_scanned_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("state IN ('received', 'exempt')", name="ck_student_papers_state"),
        sa.CheckConstraint("file_id IS NULL OR state = 'received'", name="ck_student_papers_file"),
        sa.UniqueConstraint("tenant_id", "student_id", "kind", "term", name="uq_student_papers"),
        sa.ForeignKeyConstraint(["tenant_id", "student_id"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["tenant_id", "actor_id"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"))
    op.execute("ALTER TABLE public.student_papers ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE public.student_papers FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY tenant_scope ON public.student_papers USING ({TENANT}) WITH CHECK ({TENANT})")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON public.student_papers TO dershane_app")


def downgrade():
    op.drop_table("student_papers")
