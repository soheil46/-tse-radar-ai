from functools import lru_cache

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="TSE_RADAR_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "development"
    log_level: str = "INFO"
    database_url: SecretStr = SecretStr(
        "postgresql+psycopg://tse_radar:tse_radar_local@localhost:5432/tse_radar"
    )
    tsetmc_base_url: str | None = None
    codal_base_url: str | None = None
    http_timeout_seconds: float = Field(default=20, gt=0, le=120)
    http_max_retries: int = Field(default=3, ge=0, le=10)
    daily_data_max_age_hours: int = Field(default=36, gt=0)
    codal_data_max_age_hours: int = Field(default=72, gt=0)

    @field_validator("log_level")
    @classmethod
    def validate_log_level(cls, value: str) -> str:
        normalized = value.upper()
        if normalized not in {"CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG"}:
            raise ValueError("log_level must be a standard Python logging level")
        return normalized


@lru_cache
def get_settings() -> Settings:
    return Settings()
