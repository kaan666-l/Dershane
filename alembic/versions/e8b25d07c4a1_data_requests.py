"""Requests about personal data, when a person left and when their data was erased."""
import sqlalchemy as sa
from alembic import op

revision = "e8b25d07c4a1"
down_revision = "d4f19b7c3e60"
branch_labels = None
depends_on = None

TENANT = "tenant_id = nullif(current_setting('app.current_tenant_id', true), '')::uuid"


def upgrade():
    op.add_column("users", sa.Column("left_at", sa.DateTime(timezone=True)))
    op.add_column("users", sa.Column("erased_at", sa.DateTime(timezone=True)))
    # The last change is the closest known moment for accounts that were closed earlier. The owner reads every tenant
    # only while row security is not forced. The table lock lasts until this commits.
    op.execute("ALTER TABLE public.users NO FORCE ROW LEVEL SECURITY")
    op.execute("UPDATE public.users SET left_at = updated_at WHERE NOT is_active AND NOT is_deleted")
    op.execute("ALTER TABLE public.users FORCE ROW LEVEL SECURITY")

    person = ["users.tenant_id", "users.id"]
    op.create_table("data_requests",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("person_id", sa.Uuid(), nullable=False),
        sa.Column("requester_id", sa.Uuid()),
        sa.Column("requester_name", sa.String(120)),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("detail", sa.String(1000)),
        sa.Column("received_on", sa.Date(), nullable=False),
        sa.Column("verified_at", sa.DateTime(timezone=True)),
        sa.Column("verified_by", sa.Uuid()),
        sa.Column("verified_how", sa.String(10)),
        sa.Column("state", sa.String(10), nullable=False, server_default="open"),
        sa.Column("answer", sa.String(1000)),
        sa.Column("closed_at", sa.DateTime(timezone=True)),
        sa.Column("closed_by", sa.Uuid()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("clock_timestamp()")),
        sa.CheckConstraint("kind IN ('access', 'correct', 'erase', 'object')", name="ck_data_request_kind"),
        sa.CheckConstraint("state IN ('open', 'answered', 'refused')", name="ck_data_request_state"),
        sa.CheckConstraint("(state = 'open') = (closed_at IS NULL)", name="ck_data_request_closed"),
        sa.CheckConstraint("state <> 'answered' OR verified_at IS NOT NULL", name="ck_data_request_verified"),
        *(sa.ForeignKeyConstraint(["tenant_id", column], person)
          for column in ("person_id", "requester_id", "verified_by", "closed_by")),
    )
    # A second press or a second device cannot open the same request twice.
    op.create_index("uq_data_request_open", "data_requests", ["tenant_id", "person_id", "kind"], unique=True,
                    postgresql_where=sa.text("state = 'open'"))
    op.execute("ALTER TABLE public.data_requests ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE public.data_requests FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY tenant_scope ON public.data_requests USING ({TENANT}) WITH CHECK ({TENANT})")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON public.data_requests TO dershane_app")


def downgrade():
    op.drop_table("data_requests")
    op.drop_column("users", "erased_at")
    op.drop_column("users", "left_at")
