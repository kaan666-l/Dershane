"""Create the risk log used by the existing guidance API."""

import sqlalchemy as sa
from alembic import op

revision = "db45ec01a78f"
down_revision = "a794b90f2c1e"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "student_risk_logs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("student_id", sa.Uuid(), nullable=False),
        sa.Column("risk_level", sa.Enum("LOW", "MEDIUM", "HIGH", "CRITICAL", name="risklevel"), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("is_resolved", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("is_deleted", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("deleted_at", sa.DateTime(timezone=True)),
        sa.ForeignKeyConstraint(["tenant_id", "student_id"], ["users.tenant_id", "users.id"]),
    )
    op.execute("ALTER TABLE public.student_risk_logs ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE public.student_risk_logs FORCE ROW LEVEL SECURITY")
    op.execute("""CREATE POLICY tenant_scope ON public.student_risk_logs
        USING (tenant_id = nullif(current_setting('app.current_tenant_id', true), '')::uuid)
        WITH CHECK (tenant_id = nullif(current_setting('app.current_tenant_id', true), '')::uuid)""")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON public.student_risk_logs TO dershane_app")


def downgrade():
    op.drop_table("student_risk_logs")
    op.execute("DROP TYPE public.risklevel")
