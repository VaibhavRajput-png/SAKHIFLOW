"""Application configuration via environment variables."""

from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings loaded from environment or .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: Literal["dev", "test", "prod"] = "dev"
    log_level: str = "INFO"
    mock_mode: bool = True

    database_url: str = "postgresql+psycopg://sakhiflow:sakhiflow@localhost:5432/sakhiflow"

    jwt_secret: str = "dev-only-sakhiflow-jwt-secret-change-me"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 1440
    dev_otp_code: str = "123456"

    asr_provider: Literal["fake", "http"] = "fake"
    tts_provider: Literal["fake", "http"] = "fake"
    llm_provider: Literal["fake", "http"] = "fake"
    vision_provider: Literal["fake", "http"] = "fake"
    speaker_provider: Literal["fake", "http"] = "fake"
    ocr_provider: Literal["fake", "http"] = "fake"

    gpu_worker_url: str = "http://localhost:8090"

    telegram_enabled: bool = False
    telegram_bot_token: str = ""
    whatsapp_enabled: bool = False
    whatsapp_verify_token: str = "dev-wa-verify-token"
    whatsapp_access_token: str = ""

    default_quorum_bps: int = 6666
    default_objection_window_hours: int = 24
    l2_consent_threshold_paise: int = 50000
    l3_consent_threshold_paise: int = 500000

    def effective_provider_mode(
        self, configured: Literal["fake", "http"]
    ) -> Literal["fake", "http"]:
        """Force fake mode whenever MOCK_MODE is enabled."""
        if self.mock_mode:
            return "fake"
        return configured


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()
