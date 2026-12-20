from sqlalchemy.types import TypeDecorator, String
from backend.app.core.encryption import encrypt_value, decrypt_value

class EncryptedString(TypeDecorator):
    """
    SQLAlchemy için otomatik şifreleme/çözme yapan özel veri tipi.
    Veritabanına yazarken şifreler, okurken çözer.
    """
    impl = String
    cache_ok = True

    def process_bind_param(self, value, dialect):
        """Python'dan veritabanına giderken çalışır (Şifreler)."""
        if value is None:
            return None
        return encrypt_value(str(value))

    def process_result_value(self, value, dialect):
        """Veritabanından Python'a gelirken çalışır (Çözer)."""
        if value is None:
            return None
        return decrypt_value(value)