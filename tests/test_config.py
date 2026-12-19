from app.config import Settings


def test_settings_normalize_api_base_url() -> None:
    settings = Settings(api_base_url="https://example.com/")
    assert settings.api_base_url == "https://example.com"


def test_settings_use_safe_defaults() -> None:
    settings = Settings()
    assert settings.request_timeout_seconds > 0
    assert settings.max_page_size == 50
    assert settings.api_key is None


def test_settings_normalize_and_validate_trongrid_configuration() -> None:
    settings = Settings(
        trongrid_api_base_url="https://api.trongrid.io/",
        trongrid_api_key="test-key",
        trongrid_page_size=100,
    )
    assert settings.trongrid_api_base_url == "https://api.trongrid.io"
    assert settings.trongrid_api_key is not None
    assert settings.trongrid_api_key.get_secret_value() == "test-key"
    assert settings.trongrid_page_size == 100


def test_settings_reject_invalid_trongrid_page_size() -> None:
    import pytest
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        Settings(trongrid_page_size=201)
