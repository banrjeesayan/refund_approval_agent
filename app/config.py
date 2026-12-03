from typing import Optional, Any
import os
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field


class Settings(BaseSettings):
    """Application configuration settings."""
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore"
    )

    # Threshold above which human approval is required (default $100.00)
    APPROVAL_THRESHOLD: float = Field(default=100.0, ge=0, allow_inf_nan=False)

    # Path to persistent SQLite database
    DATABASE_PATH: str = os.getenv("DATABASE_PATH", "data/refunds.db")

    # LLM configuration
    LLM_PROVIDER: str = "gemini"
    GEMINI_API_KEY: Optional[str] = None
    GOOGLE_API_KEY: Optional[str] = None
    GEMINI_API_KEYS: Optional[str] = None  # Comma-separated pool for rotation/fallback
    GEMINI_MODEL: str = "gemini-2.5-flash"
    OPENAI_API_KEY: Optional[str] = None

    SUPPORT_USERNAME: str = "support"
    SUPPORT_PASSWORD: Optional[str] = None
    FINANCE_USERNAME: str = "finance"
    FINANCE_PASSWORD: Optional[str] = None
    SESSION_COOKIE_SECURE: bool = False

    # Application server settings
    HOST: str = "0.0.0.0"
    PORT: int = 8000
    APP_ENV: str = "production"
    DEBUG: Any = False


settings = Settings()
