from functools import lru_cache

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="TRONSCAN_", env_file=".env", extra="ignore")

    api_base_url: str = "https://apilist.tronscanapi.com"
    api_key: SecretStr | None = None
    request_timeout_seconds: float = 15.0
    max_page_size: int = 100

    @field_validator("api_base_url")
    @classmethod
    def normalize_api_base_url(cls, value: str) -> str:
        return value.rstrip("/")


@lru_cache
def get_settings() -> Settings:
    return Settings()
