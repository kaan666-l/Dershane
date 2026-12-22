import uuid
from hashlib import sha256

from sqlalchemy import Column, DateTime, ForeignKeyConstraint, String, Uuid, text

from backend.app.database import Base, TenantIsolatedMixin

NOTICE = (
    "Kurumunuz kimlik ve iletişim bilgilerinizi hesap yönetimi için, kayıtlı olduğunuz ders, "
    "etüt, yoklama ve ödev bilgilerini eğitim takibi için işler. Erişim kurum ve rolünüzle "
    "sınırlıdır. Bu onay bilgilendirmeyi okuduğunuzu kaydeder. Onayı geri almak hesabınızı kapatmaz."
)
NOTICE_VERSION = sha256(NOTICE.encode()).hexdigest()


class AuditLog(TenantIsolatedMixin, Base):
    __tablename__ = "audit_logs"
    __table_args__ = (ForeignKeyConstraint(["tenant_id", "user_id"], ["users.tenant_id", "users.id"]),)

    id = Column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id = Column(Uuid, nullable=False)
    actor_role = Column(String(32))
    action = Column(String(32), nullable=False)
    path = Column(String(255), nullable=False)
    version = Column(String(64))
    created_at = Column(DateTime(timezone=True), server_default=text("clock_timestamp()"), nullable=False)


def record(db, user, action, path, version=None):
    db.add(AuditLog(tenant_id=user.tenant_id, user_id=user.id, actor_role=user.role.value,
                    action=action, path=path, version=version))