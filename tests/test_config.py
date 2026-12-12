from app.config import Settings


def test_settings_normalize_api_base_url() -> None:
    settings = Settings(api_base_url="https://example.com/")
    assert settings.api_base_url == "https://example.com"


def test_settings_use_safe_defaults() -> None:
    settings = Settings()
    assert settings.request_timeout_seconds > 0
    assert settings.max_page_size == 100
    assert settings.api_key is None
