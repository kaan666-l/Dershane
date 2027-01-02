"""What became of every e-mail and mobile notification that left the application."""
import sqlalchemy as sa
from alembic import op

revision = "f3d96a1e7b28"
down_revision = "e8b25d07c4a1"
branch_labels = None
depends_on = None

TENANT = "tenant_id = nullif(current_setting('app.current_tenant_id', true), '')::uuid"


def upgrade():
    op.create_table("deliveries",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("channel", sa.String(5), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("error", sa.String(300)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("clock_timestamp()")),
        sa.CheckConstraint("channel IN ('mail', 'push')", name="ck_delivery_channel"),
        sa.ForeignKeyConstraint(["tenant_id", "user_id"], ["users.tenant_id", "users.id"], ondelete="CASCADE"),
    )
    op.create_index("ix_deliveries_tenant_created", "deliveries", ["tenant_id", "created_at"])
    op.execute("ALTER TABLE public.deliveries ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE public.deliveries FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY tenant_scope ON public.deliveries USING ({TENANT}) WITH CHECK ({TENANT})")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON public.deliveries TO dershane_app")


def downgrade():
    op.drop_table("deliveries")
