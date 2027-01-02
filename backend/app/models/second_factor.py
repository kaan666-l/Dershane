"""Girişin ikinci adımı. Anahtar şifreli, kurtarma kodları yalnız özet olarak saklanır."""
from sqlalchemy import BigInteger, Column, DateTime, ForeignKey, ForeignKeyConstraint, LargeBinary, Uuid
from sqlalchemy.dialects.postgresql import ARRAY

from backend.app.database import Base
from backend.app.security import EncryptedString


class SecondFactor(Base):
    __tablename__ = "second_factors"
    __table_args__ = (ForeignKeyConstraint(["tenant_id", "user_id"], ["users.tenant_id", "users.id"],
                                           ondelete="CASCADE"),)

    tenant_id = Column(Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True)
    user_id = Column(Uuid, primary_key=True)
    secret = Column(EncryptedString, nullable=False)
    confirmed_at = Column(DateTime(timezone=True))  # Boşsa kurulum bitmemiştir ve girişte kod istenmez.
    last_step = Column(BigInteger, nullable=False, default=0)  # Kullanılan kodun 30 saniyelik dilimi. Aynı kod ikinci kez geçmez.
    recovery = Column(ARRAY(LargeBinary), nullable=False, default=list)
