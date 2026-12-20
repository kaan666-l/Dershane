from __future__ import annotations
"""
Uygulama Ayarları (pydantic-settings) — `app/core/config.py`
"""



from functools import lru_cache
from zoneinfo import ZoneInfo
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # --- Veritabanı ---
    DATABASE_URL: str = (
        "postgresql+asyncpg://dershane_user:dershane_pass@localhost:5432/dershane_saas"
    )

    # --- JWT / Auth ---
    SECRET_KEY: str
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60

    # --- KVKK Alan-Bazlı Şifreleme (Fernet) ---
    FERNET_KEY: str
    HMAC_INDEX_KEY: str

    # --- Adım 3: Etüt/Randevu Modülü ---
    APP_TIMEZONE: str = "Europe/Istanbul"
    WEEKLY_STUDY_SESSION_LIMIT: int = 2


@lru_cache
def get_settings() -> Settings:
    """Settings'i process boyunca tek sefer oluşturup cache'ler."""
    return Settings()


settings = get_settings()

# study_sessions.py ve schemas/study.py'nin ortak kullanması için ZoneInfo nesnesi
APP_TZ = ZoneInfo(settings.APP_TIMEZONE)