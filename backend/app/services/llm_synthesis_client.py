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

import hashlib
import json
import logging
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache import cache_get, cache_set, get_redis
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


_LLM_TELEMETRY_REDIS_KEY = "sgi:llm:telemetry:v1"
_LLM_TELEMETRY_TTL_SECONDS = 30 * 24 * 3600


class LlmSynthesisClient:
    """Orquestra chamadas opcionais ao LLM selecionado pelo SuperAdmin (com fallback)."""

    def __init__(self) -> None:
        self._telemetry: dict[str, Any] = {
            "total_calls": 0,
            "cache_hits": 0,
            "successes": 0,
            "fallbacks": 0,
            "total_latency_ms": 0.0,
            "errors_by_provider": {},
            "last_error_by_provider": {},
            "last_success_provider": None,
            "last_success_model": None,
            "last_success_at": None,
        }

    def get_telemetry_snapshot(self) -> dict[str, Any]:
        successes = int(self._telemetry["successes"])
        avg_ms = (
            round(float(self._telemetry["total_latency_ms"]) / successes, 1)
            if successes > 0
            else 0.0
        )
        return {
            "total_calls": int(self._telemetry["total_calls"]),
            "cache_hits": int(self._telemetry["cache_hits"]),
            "successes": successes,
            "fallbacks": int(self._telemetry["fallbacks"]),
            "avg_latency_ms": avg_ms,
            "errors_by_provider": dict(self._telemetry["errors_by_provider"]),
            "last_error_by_provider": dict(self._telemetry["last_error_by_provider"]),
            "last_success_provider": self._telemetry["last_success_provider"],
            "last_success_model": self._telemetry["last_success_model"],
            "last_success_at": self._telemetry["last_success_at"],
        }

    async def _persist_telemetry_update(
        self,
        *,
        inc_int: dict[str, int] | None = None,
        inc_float: dict[str, float] | None = None,
        set_str: dict[str, str] | None = None,
    ) -> None:
        """Persiste incrementos e metadados de telemetria no Redis (fail-safe)."""
        try:
            redis = await get_redis()
            if not redis:
                return
            for field, delta in (inc_int or {}).items():
                await redis.hincrby(_LLM_TELEMETRY_REDIS_KEY, field, int(delta))
            for field, delta in (inc_float or {}).items():
                await redis.hincrbyfloat(_LLM_TELEMETRY_REDIS_KEY, field, float(delta))
            if set_str:
                await redis.hset(_LLM_TELEMETRY_REDIS_KEY, mapping=set_str)
            await redis.expire(_LLM_TELEMETRY_REDIS_KEY, _LLM_TELEMETRY_TTL_SECONDS)
        except Exception:
            pass

    async def get_telemetry_snapshot_async(self) -> dict[str, Any]:
        """Lê telemetria agregada do Redis (sobrevive a restarts/workers), com fallback em memória."""
        try:
            redis = await get_redis()
            if redis:
                raw = await redis.hgetall(_LLM_TELEMETRY_REDIS_KEY)
                if raw:
                    decoded = {
                        (k.decode("utf-8") if isinstance(k, bytes) else str(k)): (
                            v.decode("utf-8") if isinstance(v, bytes) else str(v)
                        )
                        for k, v in raw.items()
                    }
                    total_calls = int(decoded.get("total_calls", 0))
                    cache_hits = int(decoded.get("cache_hits", 0))
                    successes = int(decoded.get("successes", 0))
                    fallbacks = int(decoded.get("fallbacks", 0))
                    total_latency_ms = float(decoded.get("total_latency_ms", 0.0))
                    avg_ms = (
                        round(total_latency_ms / successes, 1)
                        if successes > 0
                        else 0.0
                    )
                    errors_by_provider: dict[str, int] = {}
                    last_error_by_provider: dict[str, str] = {}
                    for key, val in decoded.items():
                        if key.startswith("err_cnt:"):
                            errors_by_provider[key[len("err_cnt:"):]] = int(val)
                        elif key.startswith("err_last:"):
                            last_error_by_provider[key[len("err_last:"):]] = val
                    return {
                        "total_calls": total_calls,
                        "cache_hits": cache_hits,
                        "successes": successes,
                        "fallbacks": fallbacks,
                        "avg_latency_ms": avg_ms,
                        "errors_by_provider": errors_by_provider,
                        "last_error_by_provider": last_error_by_provider,
                        "last_success_provider": decoded.get("last_success_provider"),
                        "last_success_model": decoded.get("last_success_model"),
                        "last_success_at": decoded.get("last_success_at"),
                    }
        except Exception:
            pass
        return self.get_telemetry_snapshot()

    def _record_error(self, provider_name: str, reason: str) -> None:
        errors = self._telemetry["errors_by_provider"]
        errors[provider_name] = int(errors.get(provider_name, 0)) + 1
        self._telemetry["last_error_by_provider"][provider_name] = reason[:200]

    async def _record_error_async(self, provider_name: str, reason: str) -> None:
        self._record_error(provider_name, reason)
        await self._persist_telemetry_update(
            inc_int={f"err_cnt:{provider_name}": 1},
            set_str={f"err_last:{provider_name}": reason[:200]},
        )

    @staticmethod
    def _sanitize_history(
        history: list[dict[str, str]] | None,
    ) -> list[dict[str, str]]:
        if not history:
            return []
        cleaned: list[dict[str, str]] = []
        for item in history[-6:]:
            if not isinstance(item, dict):
                continue
            role = str(item.get("role") or "").strip().lower()
            content = str(item.get("content") or "").strip()
            if role in {"user", "assistant"} and content:
                cleaned.append({"role": role, "content": content[:1500]})
        return cleaned

    @staticmethod
    def _cache_key(
        *,
        provider: str,
        model: str,
        context_label: str,
        system_prompt: str,
        user_prompt: str,
        expect_json: bool,
    ) -> str:
        digest = hashlib.sha256(
            f"{provider}|{model}|{context_label}|{expect_json}|{system_prompt}|{user_prompt}".encode(
                "utf-8"
            )
        ).hexdigest()
        return f"sgi:llm:v1:{digest}"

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
        history: list[dict[str, str]] | None = None,
        cache_ttl_seconds: int = 0,
    ) -> LlmSynthesisResult | None:
        await self._sync_if_possible(db)
        candidates = self._candidate_providers()
        if not candidates:
            return None

        clean_history = self._sanitize_history(history)
        self._telemetry["total_calls"] += 1
        await self._persist_telemetry_update(inc_int={"total_calls": 1})

        use_cache = cache_ttl_seconds > 0 and not clean_history
        if use_cache:
            primary_pid, _, primary_model = candidates[0]
            ckey = self._cache_key(
                provider=primary_pid.value,
                model=primary_model,
                context_label=context_label,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                expect_json=expect_json,
            )
            try:
                cached_raw = await cache_get(ckey)
                if isinstance(cached_raw, dict) and cached_raw.get("text"):
                    self._telemetry["cache_hits"] += 1
                    await self._persist_telemetry_update(inc_int={"cache_hits": 1})
                    return LlmSynthesisResult(
                        text=str(cached_raw["text"]),
                        provider=str(cached_raw.get("provider", primary_pid.value)),
                        model=str(cached_raw.get("model", primary_model)),
                        parsed_json=cached_raw.get("parsed_json"),
                    )
            except Exception:
                pass

        for pid, api_key, model in candidates:
            t0 = time.perf_counter()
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
                    history=clean_history,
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
                    history=clean_history,
                )
            if res is not None:
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                now_iso = datetime.now(timezone.utc).isoformat()
                self._telemetry["successes"] += 1
                self._telemetry["total_latency_ms"] += elapsed_ms
                self._telemetry["last_success_provider"] = res.provider
                self._telemetry["last_success_model"] = res.model
                self._telemetry["last_success_at"] = now_iso
                await self._persist_telemetry_update(
                    inc_int={"successes": 1},
                    inc_float={"total_latency_ms": elapsed_ms},
                    set_str={
                        "last_success_provider": res.provider,
                        "last_success_model": res.model,
                        "last_success_at": now_iso,
                    },
                )
                if use_cache:
                    ckey = self._cache_key(
                        provider=res.provider,
                        model=res.model,
                        context_label=context_label,
                        system_prompt=system_prompt,
                        user_prompt=user_prompt,
                        expect_json=expect_json,
                    )
                    try:
                        await cache_set(
                            ckey,
                            {
                                "text": res.text,
                                "provider": res.provider,
                                "model": res.model,
                                "parsed_json": res.parsed_json,
                            },
                            ttl=cache_ttl_seconds,
                        )
                    except Exception:
                        pass
                return res

        self._telemetry["fallbacks"] += 1
        await self._persist_telemetry_update(inc_int={"fallbacks": 1})
        return None

    async def probe_provider_model(
        self,
        *,
        provider_id: ProviderId,
        api_key: str,
        model: str,
        timeout_seconds: float = 12.0,
    ) -> tuple[bool, str]:
        """Executa probe real de geração mínima para validar chave, modelo e cota."""
        if provider_id == ProviderId.GEMINI:
            res = await self._call_gemini(
                api_key=api_key,
                model=model,
                system_prompt="Responda apenas OK.",
                user_prompt="Teste de conectividade.",
                max_tokens=16,
                temperature=0.0,
                expect_json=False,
                timeout_seconds=timeout_seconds,
                context_label="probe",
                history=[],
            )
        else:
            res = await self._call_openai_compatible(
                provider_id=provider_id,
                api_key=api_key,
                model=model,
                system_prompt="Responda apenas OK.",
                user_prompt="Teste de conectividade.",
                max_tokens=16,
                temperature=0.0,
                expect_json=False,
                timeout_seconds=timeout_seconds,
                context_label="probe",
                history=[],
            )
        if res is not None and res.text:
            return True, f"Modelo '{model}' respondeu com sucesso."
        last_err = self._telemetry["last_error_by_provider"].get(provider_id.value)
        detail = f" ({last_err})" if last_err else ""
        return False, f"Falha ao gerar resposta com o modelo '{model}'{detail}."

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
        history: list[dict[str, str]] | None = None,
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

        contents: list[dict[str, Any]] = []
        for turn in history or []:
            gemini_role = "model" if turn["role"] == "assistant" else "user"
            contents.append({"role": gemini_role, "parts": [{"text": turn["content"]}]})
        contents.append({"role": "user", "parts": [{"text": user_prompt}]})

        payload: dict[str, Any] = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": contents,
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
                await self._record_error_async(
                    ProviderId.GEMINI.value, f"HTTP {resp.status_code}"
                )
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
        history: list[dict[str, str]] | None = None,
    ) -> LlmSynthesisResult | None:
        url = _OPENAI_COMPAT_URLS.get(provider_id)
        if not url:
            return None
        messages: list[dict[str, str]] = [{"role": "system", "content": system_prompt}]
        for turn in history or []:
            messages.append({"role": turn["role"], "content": turn["content"]})
        messages.append({"role": "user", "content": user_prompt})

        body: dict[str, Any] = {
            "model": model,
            "messages": messages,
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
                await self._record_error_async(
                    provider_id.value, f"HTTP {resp.status_code}"
                )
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
