"""People who ask about a place before they register, every talk with them, and what they agreed to be contacted by."""
import sqlalchemy as sa
from alembic import op

revision = "e2a95c7d1f36"
down_revision = "d7f14b8a0c53"
branch_labels = None
depends_on = None

TENANT = "tenant_id = nullif(current_setting('app.current_tenant_id', true), '')::uuid"


def upgrade():
    op.create_table("candidates",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("first_name", sa.String(100), nullable=False),
        sa.Column("last_name", sa.String(100), nullable=False),
        sa.Column("level", sa.String(20)),
        sa.Column("school", sa.String(120)),
        sa.Column("contact_first", sa.String(100)),
        sa.Column("contact_last", sa.String(100)),
        sa.Column("relation", sa.String(10)),
        sa.Column("phone", sa.String(25)),
        sa.Column("email", sa.String(255)),
        sa.Column("source", sa.String(10), nullable=False),
        sa.Column("state", sa.String(11), nullable=False, server_default="new"),
        sa.Column("next_kind", sa.String(11)),
        sa.Column("next_at", sa.DateTime(timezone=True)),
        sa.Column("offer_amount", sa.Numeric(10, 2)),
        sa.Column("offer_count", sa.Integer()),
        sa.Column("offer_until", sa.Date()),
        *(sa.Column(name, sa.Boolean(), nullable=False, server_default=sa.false()) for name in ("allow_call", "allow_message", "allow_email")),
        sa.Column("allowed_how", sa.String(8)),
        sa.Column("allowed_at", sa.DateTime(timezone=True)),
        sa.Column("student_id", sa.Uuid()),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("clock_timestamp()")),
        sa.Column("closed_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("source IN ('advice', 'web', 'social', 'phone', 'visit', 'event', 'other')", name="ck_candidate_source"),
        sa.CheckConstraint("state IN ('new', 'meeting', 'scholarship', 'offer', 'won', 'lost')", name="ck_candidate_state"),
        sa.CheckConstraint("relation IN ('anne', 'baba', 'vasi', 'diger')", name="ck_candidate_relation"),
        sa.CheckConstraint("next_kind IN ('call', 'meeting', 'scholarship') AND next_at IS NOT NULL OR next_kind IS NULL AND next_at IS NULL",
                           name="ck_candidate_next"),
        sa.CheckConstraint("(state IN ('won', 'lost')) = (closed_at IS NOT NULL) AND (state = 'won' OR student_id IS NULL)", name="ck_candidate_closed"),
        sa.CheckConstraint("(offer_amount IS NULL) = (offer_count IS NULL) AND (offer_amount IS NULL OR offer_amount > 0)", name="ck_candidate_offer"),
        sa.CheckConstraint("NOT (allow_call OR allow_message OR allow_email) OR allowed_how IS NOT NULL AND allowed_at IS NOT NULL",
                           name="ck_candidate_permission"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_candidates_tenant_id_id"),
        sa.ForeignKeyConstraint(["tenant_id", "student_id"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["tenant_id", "created_by"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"))
    op.create_index("ix_candidates_state", "candidates", ["tenant_id", "state", "next_at"])
    op.create_index("ix_candidates_student", "candidates", ["tenant_id", "student_id"])
    op.create_table("candidate_events",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("candidate_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(11), nullable=False),
        sa.Column("text", sa.String(1000), nullable=False),
        sa.Column("actor_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("clock_timestamp()")),
        sa.ForeignKeyConstraint(["tenant_id", "candidate_id"], ["candidates.tenant_id", "candidates.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["tenant_id", "actor_id"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"))
    op.create_index("ix_candidate_events", "candidate_events", ["tenant_id", "candidate_id", "created_at"])
    for table in ("candidates", "candidate_events"):
        op.execute(f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE public.{table} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY tenant_scope ON public.{table} USING ({TENANT}) WITH CHECK ({TENANT})")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON public.candidates TO dershane_app")
    # What was said is never rewritten. It goes away only with the candidate.
    op.execute("REVOKE ALL ON public.candidate_events FROM dershane_app")
    op.execute("GRANT SELECT, INSERT, DELETE ON public.candidate_events TO dershane_app")


def downgrade():
    op.drop_table("candidate_events")
    op.drop_table("candidates")
