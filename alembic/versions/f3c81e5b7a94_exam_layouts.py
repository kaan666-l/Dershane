"""How the columns of a result list that an institution receives are read."""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "f3c81e5b7a94"
down_revision = "e1a47d9c3b62"
branch_labels = None
depends_on = None

TENANT = "tenant_id = nullif(current_setting('app.current_tenant_id', true), '')::uuid"


def upgrade():
    op.create_table("exam_layouts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("name", sa.String(60), nullable=False),
        sa.Column("header", sa.String(64), nullable=False),
        sa.Column("plan", JSONB(), nullable=False),
        sa.Column("actor_id", sa.Uuid(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.clock_timestamp()),
        sa.UniqueConstraint("tenant_id", "header", name="uq_exam_layouts_header"),
        sa.ForeignKeyConstraint(["tenant_id", "actor_id"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"))
    op.execute("ALTER TABLE public.exam_layouts ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE public.exam_layouts FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY tenant_scope ON public.exam_layouts USING ({TENANT}) WITH CHECK ({TENANT})")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON public.exam_layouts TO dershane_app")


def downgrade():
    op.drop_table("exam_layouts")
