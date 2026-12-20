"""add payment method and approved by to installments

Revision ID: 616381b01311
Revises: eab8b18cd133
Create Date: 2026-09-27 13:44:21.141595

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
import app

# revision identifiers, used by Alembic.
revision: str = '616381b01311'
down_revision: Union[str, Sequence[str], None] = 'eab8b18cd133'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # 1. Önce PostgreSQL tarafında paymentmethod ENUM tipini açıkça yaratıyoruz
    payment_method_enum = postgresql.ENUM('CASH', 'BANK_TRANSFER', 'CREDIT_CARD', 'PROMISSORY_NOTE', name='paymentmethod')
    payment_method_enum.create(op.get_bind(), checkfirst=True)

    # 2. Kolonları ve foreign key'i güvenle ekliyoruz
    op.add_column('installments', sa.Column('payment_method', sa.Enum('CASH', 'BANK_TRANSFER', 'CREDIT_CARD', 'PROMISSORY_NOTE', name='paymentmethod'), nullable=True))
    op.add_column('installments', sa.Column('approved_by_id', sa.UUID(), nullable=True))
    op.create_foreign_key(None, 'installments', 'users', ['approved_by_id'], ['id'])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint(None, 'installments', type_='foreignkey')
    op.drop_column('installments', 'approved_by_id')
    op.drop_column('installments', 'payment_method')
    
    # Geri alırken enum tipini de veritabanından siliyoruz
    payment_method_enum = postgresql.ENUM('CASH', 'BANK_TRANSFER', 'CREDIT_CARD', 'PROMISSORY_NOTE', name='paymentmethod')
    payment_method_enum.drop(op.get_bind(), checkfirst=True)