from cryptography.fernet import Fernet
import os

_ENCRYPTION_KEY = os.getenv("ENCRYPTION_KEY")
if not _ENCRYPTION_KEY:
    _ENCRYPTION_KEY = Fernet.generate_key().decode()

cipher_suite = Fernet(_ENCRYPTION_KEY.encode())

def encrypt_value(plaintext: str | None) -> str | None:
    """Veriyi veritabanına kaydetmeden önce şifreler."""
    if not plaintext:
        return plaintext
    return cipher_suite.encrypt(plaintext.encode()).decode()

def decrypt_value(ciphertext: str | None) -> str | None:
    """Veritabanından okunan şifreli veriyi çözer."""
    if not ciphertext:
        return ciphertext
    try:
        return cipher_suite.decrypt(ciphertext.encode()).decode()
    except Exception:
        return ciphertext  # Eğer çözme başarısız olursa, orijinal şifreli metni döndür
