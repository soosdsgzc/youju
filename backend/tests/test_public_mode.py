"""The distributed app starts in offline mode even with an inherited host setting."""
import secrets

from app.core import config


def test_model_requires_explicit_opt_in(monkeypatch):
    credential = secrets.token_urlsafe(24)
    monkeypatch.setattr(config, "_parse_dotenv", lambda _: {})
    monkeypatch.setenv("APIEX_API_KEY", credential)
    monkeypatch.delenv("YOUJU_ENABLE_MODEL", raising=False)
    assert not config.load_settings().api_key_configured
    monkeypatch.setenv("YOUJU_ENABLE_MODEL", "1")
    assert config.load_settings().api_key_configured


def test_empty_credential_keeps_model_off(monkeypatch):
    monkeypatch.setattr(config, "_parse_dotenv", lambda _: {})
    monkeypatch.setenv("YOUJU_ENABLE_MODEL", "1")
    monkeypatch.delenv("APIEX_API_KEY", raising=False)
    assert not config.load_settings().api_key_configured
