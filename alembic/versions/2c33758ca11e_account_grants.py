"""Single-use account actions and refresh grants."""
from alembic import op
import sqlalchemy as sa

revision = "2c33758ca11e"
down_revision = "afe181cc40b7"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("email_verified", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_table(
        "account_grants",
        sa.Column("tenant_id", sa.Uuid(), primary_key=True),
        sa.Column("digest", sa.LargeBinary(), primary_key=True),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("purpose", sa.String(10), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id", "user_id"], ["users.tenant_id", "users.id"], ondelete="CASCADE"),
        sa.CheckConstraint("purpose IN ('verify','reset','refresh')"),
    )
    op.create_index("ix_grant_user", "account_grants", ["tenant_id", "user_id"])
    op.execute("ALTER TABLE public.account_grants ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE public.account_grants FORCE ROW LEVEL SECURITY")
    op.execute("""CREATE POLICY tenant_scope ON public.account_grants
        USING (tenant_id = nullif(current_setting('app.current_tenant_id', true), '')::uuid)
        WITH CHECK (tenant_id = nullif(current_setting('app.current_tenant_id', true), '')::uuid)""")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON public.account_grants TO dershane_app")


def downgrade():
    op.drop_table("account_grants")
    op.drop_column("users", "email_verified")
