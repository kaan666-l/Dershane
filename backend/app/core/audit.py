import uuid
from hashlib import sha256

from sqlalchemy import Column, DateTime, ForeignKeyConstraint, String, Uuid, text

from backend.app.database import Base, TenantIsolatedMixin

NOTICE = (
    "Kişisel verilerinizden kurumunuz sorumludur.\n\n"
    "Kimlik, iletişim, sınıf, ders, etüt, yoklama, ödev, deneme ve öğretmen notu bilgilerini eğitim hizmetini yürütmek ve "
    "veliyi bilgilendirmek için, sözleşme ve taksit bilgilerini ödemeleri izlemek için kullanır. Hukuki sebep, kurumla "
    "yapılan eğitim sözleşmesinin yürütülmesidir. Giriş ve işlem kayıtlarını hesapları korumak için tutar. Hukuki sebep, "
    "kurumun meşru menfaatidir.\n\n"
    "Bilgiler sizden, velinizden ve kurum personelinin girdiği kayıtlardan elektronik ortamda toplanır. Yalnız görevi "
    "gereği kurum personeli, öğrencinin kendisi ve yetkili velisi görür. E-postalar kurumun kullandığı e-posta hizmetiyle "
    "gönderilir.\n\n"
    "Kanun'un 11. maddesindeki haklarınızı kullanmak için kurumunuza başvurabilirsiniz."
)


def notice_version(label, notice):
    """The mark of exactly this text. The first version is known by its words alone."""
    return sha256((notice if label == "v1.0" else label + "\n" + notice).encode()).hexdigest()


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