import pytest
from pydantic import ValidationError

from llm_app.core.config import AppSettings, get_settings


def test_app_settings_defaults() -> None:
    settings = AppSettings(_env_file=None)  # pyright: ignore[reportCallIssue]

    assert settings.log_level == 'INFO'
    assert settings.log_format == 'text'
    assert settings.log_file == ''


def test_app_settings_rejects_invalid_log_level() -> None:
    with pytest.raises(ValidationError) as exc:
        AppSettings(_env_file=None, log_level='verbose')  # pyright: ignore[reportCallIssue]
    exc_err = exc.value.errors()
    assert exc.type is ValidationError
    assert len(exc_err) == 1
    assert exc_err[0].get('type') == 'literal_error'
    assert exc_err[0].get('loc') == ('log_level',)


def test_get_settings_reads_env_and_caches(monkeypatch) -> None:
    monkeypatch.setenv('BIGMODEL_API_KEY', 'test-key')
    monkeypatch.setenv('BIGMODEL_ZAI_URL', 'http://example.test')
    monkeypatch.setenv('BIGMODEL_MODEL_NAME', 'test-model')
    get_settings.cache_clear()

    try:
        first = get_settings()
        second = get_settings()

        assert first is second
        assert first.model_name == second.model_name
    finally:
        get_settings.cache_clear()
