"""Testes para google_oauth_service (Issue #97)."""

import pytest
from app.services.google_oauth_service import (
    create_oauth_state,
    get_google_auth_url,
    verify_and_consume_oauth_state,
)
from app.core.config import settings


@pytest.mark.asyncio
async def test_oauth_state_generation_and_consumption():
    state = await create_oauth_state()
    assert isinstance(state, str)
    assert len(state) >= 16

    # Valida e consome state
    valid = await verify_and_consume_oauth_state(state)
    assert valid is True

    # Reutilizacao deve ser rejeitada
    reused = await verify_and_consume_oauth_state(state)
    assert reused is False


def test_get_google_auth_url(monkeypatch):
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "test-client-id.apps.googleusercontent.com")
    monkeypatch.setattr(settings, "GOOGLE_REDIRECT_URI", "https://sgi.com/auth/callback")
    url = get_google_auth_url("test-state-token")

    assert url.startswith("https://accounts.google.com/o/oauth2/v2/auth?")
    assert "client_id=test-client-id.apps.googleusercontent.com" in url
    assert "redirect_uri=https%3A%2F%2Fsgi.com%2Fauth%2Fcallback" in url
    assert "state=test-state-token" in url


@pytest.mark.asyncio
async def test_google_oauth_disabled_in_staging(monkeypatch):
    from app.services import auth_service

    monkeypatch.setattr(settings, "ENVIRONMENT", "staging")
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "prod-client-id.apps.googleusercontent.com")

    assert auth_service.is_google_oauth_enabled() is False
    url, enabled = await auth_service.get_google_login_url()
    assert url == ""
    assert enabled is False


@pytest.mark.asyncio
async def test_google_oauth_check_only_does_not_create_state(monkeypatch):
    from app.services import auth_service

    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "prod-client-id.apps.googleusercontent.com")

    url, enabled = await auth_service.get_google_login_url(check_only=True)
    assert url == ""
    assert enabled is True
