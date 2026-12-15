"""Serviço administrativo de configuração de provedores LLM e API Keys.

Permite que o SuperAdmin:
- Liste todos os provedores LLM suportados (Gemini, Groq, OpenAI, OpenRouter);
- Escolha qual LLM ativo será utilizado (ou modo automático / somente determinístico);
- Cadastre, atualize ou remova a API Key criptografada (Fernet) no banco de dados
  sem expor credenciais em respostas HTTP nem em logs de auditoria;
- Teste a conectividade do provedor configurado em tempo real.
"""
from __future__ import annotations

import time
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.provider_registry import (
    LLM_PROVIDER_IDS,
    LLM_PROVIDER_METADATA,
    PROVIDER_REGISTRY,
    VALID_ACTIVE_LLM_PROVIDERS,
    ProviderId,
    decrypt_secret,
    encrypt_secret,
    mask_secret,
    set_runtime_active_llm_provider,
    set_runtime_llm_model_override,
    set_runtime_provider_enabled_override,
    set_runtime_provider_key_override,
)
from app.core.provider_status import ProviderStatus
from app.models.audit_log import AuditAction
from app.models.provider_configuration import ProviderConfiguration
from app.models.system_config import SystemConfig
from app.schemas.provider_config import (
    LlmConfigResponse,
    LlmConfigUpdate,
    LlmProviderItem,
)
from app.services.audit_log_service import AuditLogService
from app.services.provider_config_service import ProviderConfigService

ACTIVE_LLM_CONFIG_KEY = "ai_active_llm_provider"


def _resolve_effective_provider(
    active_provider: str,
    providers: list[LlmProviderItem],
) -> str:
    if active_provider == "deterministic":
        return "deterministic"
    by_id = {p.provider_id: p for p in providers}
    if active_provider != "auto":
        chosen = by_id.get(active_provider)
        if chosen and chosen.is_enabled and chosen.has_api_key_configured:
            return chosen.provider_id
        return "deterministic"
    for p in providers:
        if p.is_enabled and p.has_api_key_configured:
            return p.provider_id
    return "deterministic"


class LlmConfigService:
    """Orquestra a seleção de LLM e credenciais criptografadas pelo SuperAdmin."""

    @staticmethod
    async def get_llm_config(db: AsyncSession) -> LlmConfigResponse:
        llm_ids = [pid.value for pid in LLM_PROVIDER_IDS]
        stmt = select(ProviderConfiguration).where(
            ProviderConfiguration.provider_id.in_(llm_ids)
        )
        result = await db.execute(stmt)
        db_configs = {cfg.provider_id: cfg for cfg in result.scalars().all()}

        active_res = await db.execute(
            select(SystemConfig).where(SystemConfig.key == ACTIVE_LLM_CONFIG_KEY)
        )
        active_cfg = active_res.scalar_one_or_none()
        active_provider = (
            active_cfg.value.strip().lower()
            if active_cfg and active_cfg.value
            else "auto"
        )
        if active_provider not in VALID_ACTIVE_LLM_PROVIDERS:
            active_provider = "auto"

        items: list[LlmProviderItem] = []
        for pid in LLM_PROVIDER_IDS:
            definition = PROVIDER_REGISTRY[pid]
            meta = LLM_PROVIDER_METADATA[pid]
            db_cfg = db_configs.get(pid.value)

            db_key = decrypt_secret(db_cfg.api_key_encrypted) if db_cfg else None
            env_key = (
                getattr(settings, definition.env_key_var, None)
                if definition.env_key_var
                else None
            )
            env_key_clean = str(env_key).strip() if env_key else None
            effective_key = db_key or env_key_clean
            key_source = (
                "database"
                if db_key
                else ("env" if env_key_clean else "none")
            )

            default_model = str(meta["default_model"])
            env_model_var = str(meta.get("env_model_var") or "")
            env_model = (
                str(getattr(settings, env_model_var, "") or "").strip()
                if env_model_var
                else ""
            )
            custom_model = (
                str(db_cfg.custom_headers.get("model") or "").strip()
                if db_cfg and isinstance(db_cfg.custom_headers, dict)
                else ""
            )
            selected_model = custom_model or env_model or default_model
            available_models = list(meta.get("available_models", [default_model]))  # type: ignore[arg-type]
            if selected_model and selected_model not in available_models:
                available_models.insert(0, selected_model)

            items.append(
                LlmProviderItem(
                    provider_id=pid.value,
                    display_name=definition.display_name,
                    description=definition.description,
                    pricing_tier=str(meta.get("pricing_tier", "free_tier")),
                    default_model=default_model,
                    selected_model=selected_model,
                    available_models=available_models,
                    is_enabled=db_cfg.is_enabled if db_cfg is not None else True,
                    has_api_key_configured=bool(effective_key),
                    api_key_source=key_source,
                    api_key_masked=mask_secret(effective_key),
                    status=db_cfg.status if db_cfg else ProviderStatus.OK.value,
                    last_health_check_at=(
                        db_cfg.last_health_check_at if db_cfg else None
                    ),
                    last_error_message=(
                        db_cfg.last_error_message if db_cfg else None
                    ),
                    doc_url=definition.doc_url,
                )
            )

        effective_provider = _resolve_effective_provider(active_provider, items)
        from app.services.llm_synthesis_client import llm_synthesis_client

        return LlmConfigResponse(
            active_provider=active_provider,
            effective_provider=effective_provider,
            providers=items,
            telemetry=await llm_synthesis_client.get_telemetry_snapshot_async(),
        )

    @staticmethod
    async def update_llm_config(
        *,
        data: LlmConfigUpdate,
        user_id: int,
        db: AsyncSession,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> LlmConfigResponse:
        audit_old: dict[str, Any] = {}
        audit_new: dict[str, Any] = {}
        runtime_changed = False

        if data.active_provider is not None:
            cleaned_active = data.active_provider.strip().lower()
            if cleaned_active not in VALID_ACTIVE_LLM_PROVIDERS:
                raise ValueError(
                    f"Provedor LLM inválido: {data.active_provider}"
                )
            active_res = await db.execute(
                select(SystemConfig).where(
                    SystemConfig.key == ACTIVE_LLM_CONFIG_KEY
                )
            )
            active_cfg = active_res.scalar_one_or_none()
            audit_old["active_provider"] = (
                active_cfg.value if active_cfg else "auto"
            )
            if active_cfg is None:
                active_cfg = SystemConfig(
                    key=ACTIVE_LLM_CONFIG_KEY,
                    value=cleaned_active,
                    description=(
                        "Provedor LLM selecionado pelo SuperAdmin "
                        "(auto, gemini, groq, openai, openrouter ou deterministic)"
                    ),
                    is_public=False,
                )
                db.add(active_cfg)
            else:
                active_cfg.value = cleaned_active
            audit_new["active_provider"] = cleaned_active
            set_runtime_active_llm_provider(cleaned_active)
            runtime_changed = True

        if data.provider_id is not None:
            cleaned_pid = data.provider_id.strip().lower()
            try:
                pid_enum = ProviderId(cleaned_pid)
            except ValueError as exc:
                raise ValueError(
                    f"Provedor LLM desconhecido: {data.provider_id}"
                ) from exc
            if pid_enum not in LLM_PROVIDER_IDS:
                raise ValueError(
                    f"Provedor '{data.provider_id}' não é um provedor LLM."
                )

            definition = PROVIDER_REGISTRY[pid_enum]
            res = await db.execute(
                select(ProviderConfiguration).where(
                    ProviderConfiguration.provider_id == pid_enum.value
                )
            )
            db_cfg = res.scalar_one_or_none()

            old_headers = (
                dict(db_cfg.custom_headers)
                if db_cfg and isinstance(db_cfg.custom_headers, dict)
                else {}
            )
            audit_old["provider_id"] = pid_enum.value
            audit_old["is_enabled"] = (
                db_cfg.is_enabled if db_cfg is not None else True
            )
            audit_old["model"] = old_headers.get("model")
            audit_old["has_api_key"] = bool(
                db_cfg and db_cfg.api_key_encrypted
            )

            if db_cfg is None:
                db_cfg = ProviderConfiguration(
                    provider_id=pid_enum.value,
                    is_enabled=(
                        True if data.is_enabled is None else data.is_enabled
                    ),
                    priority=definition.default_priority,
                    base_url=None,
                    timeout_seconds=definition.default_timeout_seconds,
                    custom_headers={},
                    status=ProviderStatus.OK.value,
                )
                db.add(db_cfg)

            if data.is_enabled is not None:
                db_cfg.is_enabled = data.is_enabled
                set_runtime_provider_enabled_override(
                    pid_enum, db_cfg.is_enabled
                )
                runtime_changed = True

            if data.clear_api_key:
                db_cfg.api_key_encrypted = None
                set_runtime_provider_key_override(pid_enum, None)
                runtime_changed = True
            elif data.api_key is not None and data.api_key.strip():
                cleaned_key = data.api_key.strip()
                db_cfg.api_key_encrypted = encrypt_secret(cleaned_key)
                set_runtime_provider_key_override(pid_enum, cleaned_key)
                runtime_changed = True

            if data.model is not None:
                cleaned_model = data.model.strip()
                new_headers = dict(old_headers)
                if cleaned_model:
                    new_headers["model"] = cleaned_model
                else:
                    new_headers.pop("model", None)
                db_cfg.custom_headers = new_headers
                set_runtime_llm_model_override(pid_enum, cleaned_model or None)
                runtime_changed = True

            audit_new["provider_id"] = pid_enum.value
            audit_new["is_enabled"] = db_cfg.is_enabled
            audit_new["model"] = (
                db_cfg.custom_headers.get("model")
                if isinstance(db_cfg.custom_headers, dict)
                else None
            )
            audit_new["has_api_key"] = bool(db_cfg.api_key_encrypted)

        await db.commit()

        if runtime_changed:
            version = await ProviderConfigService._bump_runtime_keys_version()
            if version is not None:
                ProviderConfigService._runtime_keys_version = version
            ProviderConfigService._runtime_keys_synced_at = time.monotonic()

        await AuditLogService.log_action(
            db=db,
            user_id=user_id,
            action=AuditAction.UPDATE.value,
            resource_type="LLM_CONFIG",
            resource_id=None,
            old_values=audit_old,
            new_values=audit_new,
            ip_address=ip_address,
            user_agent=user_agent,
            status="SUCCESS",
        )

        return await LlmConfigService.get_llm_config(db)
