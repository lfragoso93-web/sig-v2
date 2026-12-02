"""Cliente LLM compartilhado e governado (Gemini, Groq, OpenAI, OpenRouter).

Princípios obrigatórios:
- Nunca inventa números, cotações ou tickers: todo prompt injeta exclusivamente
  dados canônicos já calculados pelo backend.
- Precedência de configuração: seleção e API Key criptografada do Painel SuperAdmin
  -> fallback para variáveis de ambiente (.env) -> motor determinístico local.
- Fail-safe: se o modo for ``deterministic``, se nenhuma chave estiver configurada,
  ou em caso de timeout/erro de rede, retorna ``None`` para que o chamador use o
  motor determinístico auditável sem falhar a requisição.
- Nunca registra chaves ou segredos em logs.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.log_safety import sanitize_log_value
from app.core.provider_registry import (
    LLM_PROVIDER_IDS,
    ProviderId,
    get_runtime_active_llm_provider,
    get_runtime_llm_model,
    get_runtime_provider_key,
    is_runtime_provider_enabled,
)

logger = logging.getLogger(__name__)

_DEFAULT_TIMEOUT_SECONDS = 18.0

_OPENAI_COMPAT_URLS: dict[ProviderId, str] = {
    ProviderId.GROQ: "https://api.groq.com/openai/v1/chat/completions",
    ProviderId.OPENAI: "https://api.openai.com/v1/chat/completions",
    ProviderId.OPENROUTER: "https://openrouter.ai/api/v1/chat/completions",
}


@dataclass(frozen=True, slots=True)
class LlmSynthesisResult:
    text: str
    provider: str
    model: str
    parsed_json: dict[str, Any] | None = None


def _strip_json_fences(raw: str) -> str:
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()
    return cleaned


class LlmSynthesisClient:
    """Orquestra chamadas opcionais ao LLM selecionado pelo SuperAdmin (com fallback)."""

    def _candidate_providers(self) -> list[tuple[ProviderId, str, str]]:
        """Retorna lista ordenada [(ProviderId, api_key, model)] conforme seleção ativa."""
        active = get_runtime_active_llm_provider()
        if active == "deterministic":
            return []

        ordered_ids: list[ProviderId]
        if active != "auto":
            try:
                pid = ProviderId(active)
                ordered_ids = [pid] if pid in LLM_PROVIDER_IDS else []
            except ValueError:
                ordered_ids = list(LLM_PROVIDER_IDS)
        else:
            ordered_ids = list(LLM_PROVIDER_IDS)

        candidates: list[tuple[ProviderId, str, str]] = []
        for pid in ordered_ids:
            if not is_runtime_provider_enabled(pid):
                continue
            key = get_runtime_provider_key(pid)
            if not key:
                continue
            model = get_runtime_llm_model(pid)
            if model:
                candidates.append((pid, key, model))
        return candidates

    def is_configured(self) -> bool:
        return bool(self._candidate_providers())

    async def is_configured_for_db(self, db: AsyncSession | None = None) -> bool:
        await self._sync_if_possible(db)
        return self.is_configured()

    async def _sync_if_possible(self, db: AsyncSession | None) -> None:
        if not isinstance(db, AsyncSession):
            return
        try:
            from app.services.provider_config_service import ProviderConfigService

            await ProviderConfigService.ensure_runtime_key_overrides_fresh(db)
        except Exception as exc:
            logger.debug(
                "[llm_synthesis] runtime sync skipped: %s",
                sanitize_log_value(exc),
            )

    async def synthesize_text(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int = 700,
        temperature: float = 0.2,
        expect_json: bool = False,
        timeout_seconds: float = _DEFAULT_TIMEOUT_SECONDS,
        context_label: str = "sgi-ai",
        db: AsyncSession | None = None,
    ) -> LlmSynthesisResult | None:
        await self._sync_if_possible(db)
        candidates = self._candidate_providers()
        if not candidates:
            return None

        for pid, api_key, model in candidates:
            if pid == ProviderId.GEMINI:
                res = await self._call_gemini(
                    api_key=api_key,
                    model=model,
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    expect_json=expect_json,
                    timeout_seconds=timeout_seconds,
                    context_label=context_label,
                )
            else:
                res = await self._call_openai_compatible(
                    provider_id=pid,
                    api_key=api_key,
                    model=model,
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    expect_json=expect_json,
                    timeout_seconds=timeout_seconds,
                    context_label=context_label,
                )
            if res is not None:
                return res

        return None

    async def _call_gemini(
        self,
        *,
        api_key: str,
        model: str,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int,
        temperature: float,
        expect_json: bool,
        timeout_seconds: float,
        context_label: str,
    ) -> LlmSynthesisResult | None:
        url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"{model}:generateContent"
        )
        gen_config: dict[str, Any] = {
            "temperature": temperature,
            "maxOutputTokens": max_tokens,
        }
        if expect_json:
            gen_config["responseMimeType"] = "application/json"

        payload: dict[str, Any] = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": gen_config,
        }
        try:
            async with httpx.AsyncClient(timeout=timeout_seconds) as client:
                resp = await client.post(
                    url,
                    headers={"x-goog-api-key": api_key},
                    json=payload,
                )
            if resp.status_code != 200:
                logger.debug(
                    "[llm_synthesis] Gemini HTTP %s for %s",
                    resp.status_code,
                    sanitize_log_value(context_label),
                )
                return None
            candidates = resp.json().get("candidates", [])
            if not candidates:
                return None
            parts = candidates[0].get("content", {}).get("parts", [])
            text = "".join(str(p.get("text") or "") for p in parts).strip()
            if not text:
                return None
            parsed: dict[str, Any] | None = None
            if expect_json:
                try:
                    raw_obj = json.loads(_strip_json_fences(text))
                    if isinstance(raw_obj, dict):
                        parsed = raw_obj
                except json.JSONDecodeError:
                    return None
            return LlmSynthesisResult(
                text=text,
                provider=ProviderId.GEMINI.value,
                model=model,
                parsed_json=parsed,
            )
        except Exception as exc:
            logger.debug(
                "[llm_synthesis] Gemini skipped for %s: %s",
                sanitize_log_value(context_label),
                sanitize_log_value(exc),
            )
            return None

    async def _call_openai_compatible(
        self,
        *,
        provider_id: ProviderId,
        api_key: str,
        model: str,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int,
        temperature: float,
        expect_json: bool,
        timeout_seconds: float,
        context_label: str,
    ) -> LlmSynthesisResult | None:
        url = _OPENAI_COMPAT_URLS.get(provider_id)
        if not url:
            return None
        body: dict[str, Any] = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if expect_json:
            body["response_format"] = {"type": "json_object"}
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        if provider_id == ProviderId.OPENROUTER:
            headers["X-Title"] = "SGI v2"
        try:
            async with httpx.AsyncClient(timeout=timeout_seconds) as client:
                resp = await client.post(url, headers=headers, json=body)
            if resp.status_code != 200:
                logger.debug(
                    "[llm_synthesis] %s HTTP %s for %s",
                    provider_id.value,
                    resp.status_code,
                    sanitize_log_value(context_label),
                )
                return None
            choices = resp.json().get("choices", [])
            if not choices:
                return None
            text = (choices[0].get("message", {}).get("content") or "").strip()
            if not text:
                return None
            parsed: dict[str, Any] | None = None
            if expect_json:
                try:
                    raw_obj = json.loads(_strip_json_fences(text))
                    if isinstance(raw_obj, dict):
                        parsed = raw_obj
                except json.JSONDecodeError:
                    return None
            return LlmSynthesisResult(
                text=text,
                provider=provider_id.value,
                model=model,
                parsed_json=parsed,
            )
        except Exception as exc:
            logger.debug(
                "[llm_synthesis] %s skipped for %s: %s",
                provider_id.value,
                sanitize_log_value(context_label),
                sanitize_log_value(exc),
            )
            return None


llm_synthesis_client = LlmSynthesisClient()
