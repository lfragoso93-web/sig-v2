"""Testes de configuração de LLMs e API Keys criptografadas pelo SuperAdmin."""
from __future__ import annotations

from unittest.mock import AsyncMock
from urllib.parse import urlparse

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.provider_registry import (
    ProviderId,
    clear_runtime_provider_key_overrides,
    get_runtime_active_llm_provider,
    get_runtime_llm_model,
    get_runtime_provider_key,
)
from app.models.provider_configuration import ProviderConfiguration
from app.schemas.provider_config import LlmConfigUpdate
from app.services.llm_config_service import LlmConfigService
from app.services.llm_synthesis_client import llm_synthesis_client
from app.services.provider_config_service import ProviderConfigService


@pytest.mark.asyncio
async def test_llm_config_lists_all_supported_llms_and_persists_encrypted_key(
    db: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clear_runtime_provider_key_overrides()
    monkeypatch.setattr("app.core.config.settings.GEMINI_API_KEY", None)
    monkeypatch.setattr("app.core.config.settings.GROQ_API_KEY", None)
    monkeypatch.setattr("app.core.config.settings.OPENAI_API_KEY", None)
    monkeypatch.setattr("app.core.config.settings.OPENROUTER_API_KEY", None)

    try:
        initial = await LlmConfigService.get_llm_config(db)
        ids = [p.provider_id for p in initial.providers]
        assert ids == ["gemini", "groq", "openai", "openrouter"]
        assert initial.active_provider == "auto"
        assert initial.effective_provider == "deterministic"
        assert all(not p.has_api_key_configured for p in initial.providers)

        updated = await LlmConfigService.update_llm_config(
            data=LlmConfigUpdate(
                active_provider="groq",
                provider_id="groq",
                api_key="demo-panel-groq-value-999",
                model="llama-3.1-8b-instant",
                is_enabled=True,
            ),
            user_id=1,
            db=db,
        )

        assert updated.active_provider == "groq"
        assert updated.effective_provider == "groq"
        groq_item = next(p for p in updated.providers if p.provider_id == "groq")
        assert groq_item.has_api_key_configured is True
        assert groq_item.api_key_source == "database"
        assert groq_item.api_key_masked is not None
        assert "panel-groq-value" not in groq_item.api_key_masked
        assert groq_item.selected_model == "llama-3.1-8b-instant"

        # Garante persistência criptografada no banco (nunca plaintext)
        row = (
            await db.execute(
                select(ProviderConfiguration).where(
                    ProviderConfiguration.provider_id == "groq"
                )
            )
        ).scalar_one()
        assert row.api_key_encrypted is not None
        assert "demo-panel-groq-value-999" not in row.api_key_encrypted

        # Garante atualização imediata do runtime
        assert get_runtime_active_llm_provider() == "groq"
        assert get_runtime_provider_key(ProviderId.GROQ) == "demo-panel-groq-value-999"
        assert get_runtime_llm_model(ProviderId.GROQ) == "llama-3.1-8b-instant"

        # Limpar chave volta para modo determinístico efetivo
        cleared = await LlmConfigService.update_llm_config(
            data=LlmConfigUpdate(provider_id="groq", clear_api_key=True),
            user_id=1,
            db=db,
        )
        assert cleared.effective_provider == "deterministic"
        assert get_runtime_provider_key(ProviderId.GROQ) is None
    finally:
        clear_runtime_provider_key_overrides()


@pytest.mark.asyncio
async def test_llm_synthesis_client_respects_active_provider_selection(
    db: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clear_runtime_provider_key_overrides()
    monkeypatch.setattr("app.core.config.settings.GEMINI_API_KEY", "demo-env-gemini-val")
    monkeypatch.setattr("app.core.config.settings.OPENAI_API_KEY", "demo-env-openai-val")
    monkeypatch.setattr("app.core.config.settings.GROQ_API_KEY", None)
    monkeypatch.setattr("app.core.config.settings.OPENROUTER_API_KEY", None)

    called_urls: list[str] = []

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb) -> bool:
            return False

        async def post(self, url: str, headers=None, json=None):
            called_urls.append(url)
            resp = AsyncMock(spec=httpx.Response)
            resp.status_code = 200
            if urlparse(url).hostname == "api.openai.com":
                resp.json = lambda: {
                    "choices": [{"message": {"content": "Síntese OpenAI"}}]
                }
            else:
                resp.json = lambda: {
                    "candidates": [{"content": {"parts": [{"text": "Síntese Gemini"}]}}]
                }
            return resp

    monkeypatch.setattr(httpx, "AsyncClient", FakeAsyncClient)

    try:
        # Seleciona explicitamente OpenAI
        await LlmConfigService.update_llm_config(
            data=LlmConfigUpdate(active_provider="openai"),
            user_id=1,
            db=db,
        )
        res = await llm_synthesis_client.synthesize_text(
            system_prompt="sys",
            user_prompt="usr",
            db=db,
        )
        assert res is not None
        assert res.provider == "openai"
        assert res.text == "Síntese OpenAI"
        assert any(urlparse(u).hostname == "api.openai.com" for u in called_urls)

        # Seleciona modo determinístico — não dispara HTTP
        called_urls.clear()
        await LlmConfigService.update_llm_config(
            data=LlmConfigUpdate(active_provider="deterministic"),
            user_id=1,
            db=db,
        )
        res_det = await llm_synthesis_client.synthesize_text(
            system_prompt="sys",
            user_prompt="usr",
            db=db,
        )
        assert res_det is None
        assert called_urls == []
    finally:
        clear_runtime_provider_key_overrides()


@pytest.mark.asyncio
async def test_llm_provider_connectivity_probe_handles_missing_and_valid_key(
    db: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clear_runtime_provider_key_overrides()
    monkeypatch.setattr("app.core.config.settings.GEMINI_API_KEY", None)

    try:
        # Sem chave: falha controlada sem chamada externa
        missing = await ProviderConfigService.test_provider_connectivity(
            ProviderId.GEMINI.value, db
        )
        assert missing.success is False
        assert "Nenhuma API Key" in missing.message

        # Com chave salva no painel: probe envia header x-goog-api-key
        await LlmConfigService.update_llm_config(
            data=LlmConfigUpdate(
                provider_id="gemini",
                api_key="demo-panel-gemini-value-123",
            ),
            user_id=1,
            db=db,
        )
        captured_headers: list[dict[str, str]] = []

        class FakeProbeClient:
            def __init__(self, *args, **kwargs) -> None:
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, exc_type, exc, tb) -> bool:
                return False

            async def post(self, url: str, headers=None, json=None):
                captured_headers.append(dict(headers or {}))
                resp = AsyncMock(spec=httpx.Response)
                resp.status_code = 200
                resp.json = lambda: {
                    "candidates": [{"content": {"parts": [{"text": "OK"}]}}]
                }
                return resp

        monkeypatch.setattr(httpx, "AsyncClient", FakeProbeClient)
        ok = await ProviderConfigService.test_provider_connectivity(
            ProviderId.GEMINI.value, db
        )
        assert ok.success is True
        assert captured_headers[0].get("x-goog-api-key") == "demo-panel-gemini-value-123"
    finally:
        clear_runtime_provider_key_overrides()
