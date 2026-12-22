"""Append-only tenant activity and privacy acknowledgements."""
from alembic import op
import sqlalchemy as sa

revision = "df76b39482c1"
down_revision = "cde184bed1da"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("audit_logs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("action", sa.String(32), nullable=False),
        sa.Column("path", sa.String(255), nullable=False),
        sa.Column("version", sa.String(64)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("clock_timestamp()")),
        sa.ForeignKeyConstraint(["tenant_id", "user_id"], ["users.tenant_id", "users.id"]),
    )
    op.create_index("ix_audit_history", "audit_logs", ["tenant_id", "created_at"])
    op.execute("ALTER TABLE public.audit_logs ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE public.audit_logs FORCE ROW LEVEL SECURITY")
    op.execute("""CREATE POLICY tenant_scope ON public.audit_logs
        USING (tenant_id = nullif(current_setting('app.current_tenant_id', true), '')::uuid)
        WITH CHECK (tenant_id = nullif(current_setting('app.current_tenant_id', true), '')::uuid)""")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON public.audit_logs TO dershane_app")
    op.execute("""CREATE POLICY immutable ON public.audit_logs AS RESTRICTIVE
                  FOR UPDATE WITH CHECK (false)""")
    op.execute("""CREATE POLICY retain ON public.audit_logs AS RESTRICTIVE
                  FOR DELETE USING (false)""")


def downgrade():
    op.drop_table("audit_logs")
