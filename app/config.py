from functools import lru_cache

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="TRONSCAN_", env_file=".env", extra="ignore")

    api_base_url: str = "https://apilist.tronscanapi.com"
    api_key: SecretStr | None = None
    request_timeout_seconds: float = 15.0
    request_max_retries: int = 2
    retry_backoff_seconds: float = 0.25
    max_page_size: int = 50
    database_url: str = "postgresql+psycopg://tronscan:tronscan@db:5432/tronscan"
    worker_interval_seconds: int = 60
    initial_sync_lookback_days: int = 30
    max_sync_pages: int = 200

    @field_validator("api_base_url")
    @classmethod
    def normalize_api_base_url(cls, value: str) -> str:
        return value.rstrip("/")

    @field_validator("request_timeout_seconds")
    @classmethod
    def validate_timeout(cls, value: float) -> float:
        if value <= 0:
            raise ValueError("request timeout must be positive")
        return value

    @field_validator("request_max_retries")
    @classmethod
    def validate_non_negative_retries(cls, value: int) -> int:
        if value < 0:
            raise ValueError("request retries must not be negative")
        return value

    @field_validator("retry_backoff_seconds")
    @classmethod
    def validate_retry_backoff(cls, value: float) -> float:
        if value < 0:
            raise ValueError("retry backoff must not be negative")
        return value

    @field_validator(
        "max_page_size",
        "worker_interval_seconds",
        "initial_sync_lookback_days",
        "max_sync_pages",
    )
    @classmethod
    def validate_positive_integer(cls, value: int) -> int:
        if value < 1:
            raise ValueError("setting must be positive")
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
