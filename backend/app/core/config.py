from __future__ import annotations
"""
Uygulama Ayarları (pydantic-settings) — `app/core/config.py`
"""



from functools import lru_cache
from typing import Annotated, Literal
from zoneinfo import ZoneInfo
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # --- Veritabanı ---
    DATABASE_URL: str

    # --- JWT / Auth ---
    SECRET_KEY: str
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    # Arayüz API'den ayrı bir adreste açılıyorsa o adresler, virgülle. Aynı adresten sunulan kurulumda boş bırakılır.
    WEB_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173"

    # İstek sayaçları. "file": tek sunucu, kendi diskinde. "database": birden çok sunucu aynı sayaçları kullanır.
    RATE_LIMIT_STORAGE: Literal["file", "database"] = "file"

    # --- Yüklenen dosyalar ---
    # Virüs tarayıcısının (clamd) adresi, "sunucu:3310". Boşsa dosyalar taranmaz ve ekranda böyle yazar.
    FILE_SCANNER: Annotated[str, Field(pattern=r"^$|^[\w.-]+:\d{1,5}$")] = ""
    # Bir kurumun saklayabileceği toplam dosya boyutu.
    STORAGE_LIMIT_MB: Annotated[int, Field(gt=0)] = 10240

    # --- KVKK Alan-Bazlı Şifreleme (Fernet) ---
    FERNET_KEY: str
    HMAC_INDEX_KEY: str

    # --- Adım 3: Etüt/Randevu Modülü ---
    APP_TIMEZONE: str = "Europe/Istanbul"
    WEEKLY_STUDY_SESSION_LIMIT: int = 2

    @property
    def web_origins(self) -> list[str]:
        return [origin.strip().rstrip("/") for origin in self.WEB_ORIGINS.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    """Settings'i process boyunca tek sefer oluşturup cache'ler."""
    return Settings()


settings = get_settings()

# study_sessions.py ve schemas/study.py'nin ortak kullanması için ZoneInfo nesnesi
APP_TZ = ZoneInfo(settings.APP_TIMEZONE)