"""Environment-based application configuration using Pydantic Settings."""

from functools import lru_cache
import json
from pathlib import Path
from typing import Annotated, Optional

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    """Typed application settings loaded from environment variables and `.env`."""

    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[2] / ".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Application
    APP_NAME: str = "ResolveAI API"
    APP_VERSION: str = "0.1.0"
    ENVIRONMENT: str = "development"
    DEBUG: bool = False
    API_V1_PREFIX: str = "/api/v1"
    LOG_LEVEL: str = "INFO"

    # PostgreSQL Database (left unset by default to avoid hardcoded credentials)
    DATABASE_URL: Optional[str] = None
    ALEMBIC_DATABASE_URL: Optional[str] = None

    # Authentication
    JWT_SECRET_KEY: Optional[SecretStr] = None
    JWT_ACCESS_TOKEN_MINUTES: int = Field(default=15, ge=1, le=1440)
    JWT_ISSUER: str = "resolveai-api"

    # Optional informational policy assistant. Credentials remain backend-only.
    GROQ_API_KEY: Optional[SecretStr] = None
    GROQ_MODEL: str = "openai/gpt-oss-20b"
    GROQ_TIMEOUT_SECONDS: int = Field(default=30, ge=1, le=120)

    # SQLAlchemy Connection Pool
    DB_POOL_SIZE: int = 5
    DB_MAX_OVERFLOW: int = 10
    DB_POOL_RECYCLE: int = 1800
    DB_ECHO: bool = False

    # CORS
    CORS_ORIGINS: Annotated[list[str], NoDecode] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]

    # External storage metadata (actual file handling added in later phase)
    STORAGE_BACKEND: str = "local"
    LOCAL_STORAGE_PATH: str = "./storage"
    RECEIPT_MAX_UPLOAD_BYTES: int = Field(default=10 * 1024 * 1024, gt=0)

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def parse_cors_origins(cls, value: object) -> list[str]:
        """Accept either a JSON array or a comma-separated list of origins."""
        if isinstance(value, list):
            return [str(origin).strip() for origin in value if str(origin).strip()]
        if isinstance(value, str):
            raw = value.strip()
            if not raw:
                return []
            if raw.startswith("["):
                parsed = json.loads(raw)
                if not isinstance(parsed, list):
                    raise ValueError("CORS_ORIGINS JSON value must be a list of strings.")
                return [str(origin).strip() for origin in parsed if str(origin).strip()]
            return [origin.strip() for origin in raw.split(",") if origin.strip()]
        raise ValueError("CORS_ORIGINS must be a list or comma-separated string.")

    @field_validator("LOG_LEVEL", mode="before")
    @classmethod
    def normalize_log_level(cls, value: str) -> str:
        """Normalize log level strings to uppercase."""
        return value.strip().upper()

    @field_validator("DATABASE_URL", "ALEMBIC_DATABASE_URL", mode="before")
    @classmethod
    def normalize_empty_url(cls, value: Optional[str]) -> Optional[str]:
        """Treat blank env values as unset."""
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @field_validator("JWT_SECRET_KEY", mode="before")
    @classmethod
    def validate_jwt_secret(cls, value: object) -> object:
        """Reject short signing secrets without ever exposing their value."""
        if value is None or value == "":
            return None
        secret = value.get_secret_value() if isinstance(value, SecretStr) else str(value)
        if len(secret) < 32:
            raise ValueError("JWT_SECRET_KEY must contain at least 32 characters.")
        return value

    @field_validator("JWT_ISSUER")
    @classmethod
    def validate_jwt_issuer(cls, value: str) -> str:
        issuer = value.strip()
        if not issuer:
            raise ValueError("JWT_ISSUER must not be blank.")
        return issuer

    @field_validator("GROQ_MODEL")
    @classmethod
    def validate_groq_model(cls, value: str) -> str:
        model = value.strip()
        if not model:
            raise ValueError("GROQ_MODEL must not be blank.")
        return model


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()
