# Güvenlik Yardımcıları — Parola Hash'leme ve KVKK Alan Şifrelemesi
# ================================================================
# Bu modül; Argon2id ile güvenli parola hash'leme işlemlerini, Fernet tabanlı 
# simetrik şifrelemeyi (KVKK uyumlu alanlar için) ve dış modüllerle uyumluluğu 
# sağlayan geriye dönük alias tanımlamalarını barındırır.

from __future__ import annotations

import base64
import hashlib
import hmac
import os
from typing import Optional

from cryptography.fernet import Fernet
from passlib.context import CryptContext
from sqlalchemy import String
from sqlalchemy.types import TypeDecorator
from dotenv import load_dotenv

# 🚀 Uygulama çalışmadan hemen önce .env dosyasındaki ortam değişkenlerini yüklüyoruz
load_dotenv()

# Config import esnekliği (.env'den doğrudan okuma veya core.config'den alma)
try:
    from .core.config import settings
    FERNET_KEY = settings.FERNET_KEY
    HMAC_INDEX_KEY = settings.HMAC_INDEX_KEY
except (ImportError, AttributeError):
    FERNET_KEY = os.getenv("FERNET_KEY")
    HMAC_INDEX_KEY = os.getenv("HMAC_INDEX_KEY")

if not FERNET_KEY or not HMAC_INDEX_KEY:
    raise ValueError("❌ [KRİTİK HATA] .env dosyasında FERNET_KEY veya HMAC_INDEX_KEY bulunamadı!")


# ---------------------------------------------------------------------
# Parola Hash'leme (passlib + Argon2id Altyapısı)
# ---------------------------------------------------------------------
# OWASP önerilerine uygun olarak yüksek güvenlikli maliyet parametreleri 
# ile Argon2id algoritması yapılandırılır.
_pwd_context = CryptContext(
    schemes=["argon2"],
    deprecated="auto",
    argon2__time_cost=3,
    argon2__memory_cost=64 * 1024,  # Bellek maliyeti: 64 MB
    argon2__parallelism=4,          # Paralellik seviyesi
)

# Prepare Passlib's cached hash once so the first unmatched login also costs one verification.
_pwd_context.dummy_verify()


def hash_password(plain_password: str) -> str:
    # Düz metin halindeki kullanıcı parolasını Argon2id algoritmasıyla 
    # geri döndürülemez bir şekilde güvenli hash'e dönüştürür.
    return _pwd_context.hash(plain_password)


def verify_password(hashed: str | None, plain_password: str) -> bool:
    # Girilen düz metin parolanın, veritabanındaki hash ile eşleşip 
    # eşleşmediğini güvenli bir zamanlama saldırısı korumasıyla doğrular.
    # Hatalı format veya eşleşmeme durumunda hata fırlatmak yerine False döner.
    try:
        return _pwd_context.verify(plain_password, hashed)
    except ValueError:
        return False


def password_needs_rehash(hashed: str) -> bool:
    # Sistemdeki güvenlik parametreleri zamanla güncellenirse, mevcut 
    # hash'in daha güncel parametrelerle yenilenmesi gerekip gerekmediğini denetler.
    return _pwd_context.needs_update(hashed)


# ---------------------------------------------------------------------
# KVKK Kapsamındaki Hassas Veriler İçin Alan-Bazlı Şifreleme (Fernet)
# ---------------------------------------------------------------------
# Yapılandırma ayarlarından alınan anahtarlar simetrik şifreleme ve HMAC için hazırlanır.
_fernet = Fernet(FERNET_KEY.encode())
_hmac_key = HMAC_INDEX_KEY.encode()


def encrypt_data(plaintext: str) -> str:
    # TC Kimlik Numarası, telefon veya diğer KVKK hassas verilerini 
    # Fernet (AES tabanlı) simetrik şifreleme ile güvenle şifreler.
    return _fernet.encrypt(plaintext.encode()).decode()


def decrypt_data(token: str) -> str:
    # Şifrelenmiş metni yetkili ve güvenli bağlamda orijinal düz metin haline geri çözer.
    return _fernet.decrypt(token.encode()).decode()


def generate_blind_index(value: str) -> str:
    # Hassas alanlar üzerinde aranabilirlik (UNIQUE / Indexing) sağlayabilmek için 
    # tek yönlü, deterministik bir HMAC-SHA256 kör indeks (blind index) özeti üretir.
    digest = hmac.new(_hmac_key, value.encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest).decode()


class EncryptedString(TypeDecorator):
    # SQLAlchemy modellerinde string alanların veritabanına yazılırken otomatik 
    # şifrelenmesini, okunurken ise şeffaf bir şekilde çözülmesini sağlayan tip dekoratörü.

    impl = String(500)
    cache_ok = True

    def process_bind_param(self, value: Optional[str], dialect) -> Optional[str]:
        # Veritabanına yazım aşamasında veriyi şifreler.
        if value is None:
            return None
        return encrypt_data(value)

    def process_result_value(self, value: Optional[str], dialect) -> Optional[str]:
        # Veritabanından okuma aşamasında verinin şifresini çözer.
        if value is None:
            return None
        return decrypt_data(value)


# ---------------------------------------------------------------------
# GERİYE DÖNÜK UYUMLULUK ALIAS'LARI (Kapsam Genişletme Eşlemeleri)
# ---------------------------------------------------------------------
# Eski kod tabanından veya model tanımlarından gelebilecek özel adlandırmaları 
# yeni genel fonksiyonlara kusursuz şekilde yönlendirir.
encrypt_tc_no = encrypt_data
decrypt_tc_no = decrypt_data
hash_tc_no = generate_blind_index
EncryptedTCNo = EncryptedString

# KULLANICI YÖNETİMİ UYUMLULUĞU:
# Farklı servis katmanlarından gelebilecek `get_password_hash` çağrılarının 
# doğrudan `hash_password` fonksiyonuna yönlendirilmesini sağlar.
get_password_hash = hash_password

# JWT İşlemleri (Modüler ayrıştırma gereği app/core/jwt.py içerisinden içe aktarılır)
try:
    from .core.jwt import create_access_token, decode_access_token  # noqa: E402,F401
except ImportError:
    pass