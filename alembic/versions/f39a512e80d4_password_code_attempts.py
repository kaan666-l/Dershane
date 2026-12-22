"""Persist unsuccessful attempts only for pending password codes."""
from alembic import op
import sqlalchemy as sa

revision = "f39a512e80d4"
down_revision = "e17b2d4f6a98"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("account_grants", sa.Column("reset_failures", sa.SmallInteger(), nullable=True))
    op.create_check_constraint("ck_grant_reset_failures", "account_grants",
                               "reset_failures IS NULL OR (purpose = 'reset' AND reset_failures BETWEEN 0 AND 5)")


def downgrade():
    op.drop_constraint("ck_grant_reset_failures", "account_grants", type_="check")
    op.drop_column("account_grants", "reset_failures")
