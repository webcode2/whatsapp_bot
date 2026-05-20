import os
from typing import Optional
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field

class Settings(BaseSettings):
    # App Settings
    PORT: int = Field(default=8000, env="PORT")
    ENVIRONMENT: str = Field(default="development", env="ENVIRONMENT")

    # WhatsApp Cloud API Settings
    WHATSAPP_TOKEN: str = Field(..., env="WHATSAPP_TOKEN")
    WHATSAPP_PHONE_NUMBER_ID: str = Field(..., env="WHATSAPP_PHONE_NUMBER_ID")
    WHATSAPP_VERIFY_TOKEN: str = Field(..., env="WHATSAPP_VERIFY_TOKEN")
    WHATSAPP_APP_SECRET: Optional[str] = Field(default=None, env="WHATSAPP_APP_SECRET")
    WHATSAPP_API_VERSION: str = Field(default="v19.0", env="WHATSAPP_API_VERSION")

    # Database Settings
    DATABASE_URL: str = Field(..., env="DATABASE_URL")
    DATABASE_SYNC_URL: str = Field(..., env="DATABASE_SYNC_URL")

    # Redis Settings
    REDIS_URL: str = Field(..., env="REDIS_URL")

    # Qdrant Settings
    QDRANT_URL: str = Field(..., env="QDRANT_URL")

    # AI & Embedding Model Settings
    GEMINI_API_KEY: str = Field(..., env="GEMINI_API_KEY")
    LLM_MODEL: str = Field(default="gemini-1.5-flash", env="LLM_MODEL")
    EMBEDDING_MODEL: str = Field(default="models/text-embedding-004", env="EMBEDDING_MODEL")

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore"
    )

settings = Settings()
