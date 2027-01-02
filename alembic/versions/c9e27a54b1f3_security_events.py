"""Append-only security events: failed sign-ins, changes of authority, downloads and refused access."""
import sqlalchemy as sa
from alembic import op

revision = "c9e27a54b1f3"
down_revision = "b3c61f08a5d7"
branch_labels = None
depends_on = None

TENANT = "tenant_id = nullif(current_setting('app.current_tenant_id', true), '')::uuid"


def upgrade():
    op.create_table("security_events",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("actor_id", sa.Uuid()),
        sa.Column("subject_id", sa.Uuid()),
        sa.Column("related_id", sa.Uuid()),
        sa.Column("detail", sa.String(128)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("clock_timestamp()")),
        *(sa.ForeignKeyConstraint(["tenant_id", person], ["users.tenant_id", "users.id"])
          for person in ("actor_id", "subject_id", "related_id")),
    )
    op.create_index("ix_security_event_history", "security_events", ["tenant_id", "created_at"])
    op.execute("ALTER TABLE public.security_events ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE public.security_events FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY tenant_scope ON public.security_events USING ({TENANT}) WITH CHECK ({TENANT})")
    # The application can add and read, nothing else. Same rule as audit_logs.
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON public.security_events TO dershane_app")
    op.execute("CREATE POLICY immutable ON public.security_events AS RESTRICTIVE FOR UPDATE WITH CHECK (false)")
    op.execute("CREATE POLICY retain ON public.security_events AS RESTRICTIVE FOR DELETE USING (false)")


def downgrade():
    op.drop_table("security_events")
