import pytest
from pydantic import SecretStr, ValidationError

from tse_radar.config import Settings


def test_settings_load_environment_values(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TSE_RADAR_APP_ENV", "test")
    monkeypatch.setenv("TSE_RADAR_LOG_LEVEL", "debug")
    monkeypatch.setenv("TSE_RADAR_HTTP_MAX_RETRIES", "0")
    database_url = "postgresql+psycopg://user:password@localhost/test"
    monkeypatch.setenv("TSE_RADAR_DATABASE_URL", database_url)

    settings = Settings(_env_file=None)

    assert settings.app_env == "test"
    assert settings.log_level == "DEBUG"
    assert settings.http_max_retries == 0
    assert isinstance(settings.database_url, SecretStr)
    assert settings.database_url.get_secret_value() == database_url


def test_settings_reject_invalid_log_level() -> None:
    with pytest.raises(ValidationError):
        Settings(log_level="TRACE", _env_file=None)


def test_settings_reject_invalid_timeout() -> None:
    with pytest.raises(ValidationError):
        Settings(http_timeout_seconds=0, _env_file=None)
