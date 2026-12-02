"""Registry estático de provedores de mercado e proteção de segredos.

Governança:
- Provedores pertencem a workers/sincronizadores controlados.
- Nenhuma credencial completa retorna pela API (apenas mascarada).
- Fallback seguro para configurações estáticas (.env).
"""
from __future__ import annotations

import base64
from dataclasses import dataclass
from enum import StrEnum
import hashlib

from cryptography.fernet import Fernet

from app.core.config import settings


class ProviderId(StrEnum):
    BRAPI = "brapi"
    B3_COTAHIST = "b3_cotahist"
    YAHOO_FINANCE = "yahoo_finance"
    TESOURO_TRANSPARENTE = "tesouro_transparente"
    BACEN_SGS = "bacen_sgs"
    ALPHA_VANTAGE = "alpha_vantage"
    FINNHUB = "finnhub"
    TIINGO = "tiingo"
    GEMINI = "gemini"
    GROQ = "groq"
    OPENAI = "openai"
    OPENROUTER = "openrouter"


class ProviderCapability(StrEnum):
    QUOTES_INTRADAY = "quotes_intraday"
    QUOTES_HISTORICAL = "quotes_historical"
    DIVIDENDS = "dividends"
    CORPORATE_EVENTS = "corporate_events"
    FUNDAMENTALS = "fundamentals"
    BENCHMARK_RATES = "benchmark_rates"
    TREASURY_BONDS = "treasury_bonds"
    FX_RATES = "fx_rates"
    LLM_SYNTHESIS = "llm_synthesis"


@dataclass(frozen=True)
class ProviderDefinition:
    id: ProviderId
    display_name: str
    description: str
    capabilities: tuple[ProviderCapability, ...]
    default_base_url: str | None
    requires_auth: bool
    env_key_var: str | None
    is_official_authority: bool
    default_timeout_seconds: int = 30
    default_rate_limit_per_minute: int | None = None
    default_priority: int = 10
    doc_url: str | None = None
    probe_endpoint_path: str | None = None


PROVIDER_REGISTRY: dict[ProviderId, ProviderDefinition] = {
    ProviderId.B3_COTAHIST: ProviderDefinition(
        id=ProviderId.B3_COTAHIST,
        display_name="B3 / COTAHIST Oficial",
        description=(
            "Autoridade primária oficial para cotações históricas diárias "
            "e catálogo de ativos B3."
        ),
        capabilities=(
            ProviderCapability.QUOTES_HISTORICAL,
            ProviderCapability.CORPORATE_EVENTS,
        ),
        default_base_url=None,
        requires_auth=False,
        env_key_var=None,
        is_official_authority=True,
        default_timeout_seconds=60,
        default_priority=1,
        doc_url="https://www.b3.com.br",
    ),
    ProviderId.BRAPI: ProviderDefinition(
        id=ProviderId.BRAPI,
        display_name="BRAPI",
        description=(
            "Cotações em tempo real/intradiárias, proventos, dividendos e "
            "indicadores fundamentalistas."
        ),
        capabilities=(
            ProviderCapability.QUOTES_INTRADAY,
            ProviderCapability.DIVIDENDS,
            ProviderCapability.FUNDAMENTALS,
        ),
        default_base_url="https://brapi.dev",
        requires_auth=True,
        env_key_var="BRAPI_TOKEN",
        is_official_authority=False,
        default_timeout_seconds=15,
        default_rate_limit_per_minute=300,
        default_priority=5,
        doc_url="https://brapi.dev/docs",
        probe_endpoint_path="/api/available",
    ),
    ProviderId.YAHOO_FINANCE: ProviderDefinition(
        id=ProviderId.YAHOO_FINANCE,
        display_name="Yahoo Finance",
        description=(
            "Fallback explícito para ativos sem cobertura B3, benchmarks "
            "internacionais e criptoativos."
        ),
        capabilities=(
            ProviderCapability.QUOTES_HISTORICAL,
            ProviderCapability.QUOTES_INTRADAY,
        ),
        default_base_url="https://query1.finance.yahoo.com",
        requires_auth=False,
        env_key_var=None,
        is_official_authority=False,
        default_timeout_seconds=20,
        default_priority=20,
        doc_url="https://finance.yahoo.com",
        probe_endpoint_path="/v8/finance/chart/%5EBVSP?range=1d&interval=1d",
    ),
    ProviderId.TESOURO_TRANSPARENTE: ProviderDefinition(
        id=ProviderId.TESOURO_TRANSPARENTE,
        display_name="Tesouro Transparente (STN)",
        description=(
            "Autoridade oficial da STN para preços, taxas e catálogo de "
            "títulos públicos."
        ),
        capabilities=(
            ProviderCapability.TREASURY_BONDS,
        ),
        default_base_url="https://www.tesourotransparente.gov.br",
        requires_auth=False,
        env_key_var=None,
        is_official_authority=True,
        default_timeout_seconds=30,
        default_priority=1,
        doc_url="https://www.tesourotransparente.gov.br/ckan",
        probe_endpoint_path=(
            "/ckan/api/3/action/package_show?id="
            "taxas-dos-titulos-ofertados-pelo-tesouro-direto"
        ),
    ),
    ProviderId.BACEN_SGS: ProviderDefinition(
        id=ProviderId.BACEN_SGS,
        display_name="BACEN / SGS",
        description=(
            "Sistema Gerenciador de Séries Temporais do Banco Central "
            "(taxas CDI, Selic e IPCA)."
        ),
        capabilities=(
            ProviderCapability.BENCHMARK_RATES,
        ),
        default_base_url="https://api.bcb.gov.br",
        requires_auth=False,
        env_key_var=None,
        is_official_authority=True,
        default_timeout_seconds=15,
        default_priority=1,
        doc_url="https://dadosabertos.bcb.gov.br",
        probe_endpoint_path=(
            "/dados/serie/bcdata.sgs.11/dados/ultimos/1?formato=json"
        ),
    ),
    ProviderId.ALPHA_VANTAGE: ProviderDefinition(
        id=ProviderId.ALPHA_VANTAGE,
        display_name="Alpha Vantage",
        description=(
            "Provedor de taxas de câmbio (FX) e moedas internacionais."
        ),
        capabilities=(
            ProviderCapability.FX_RATES,
        ),
        default_base_url="https://www.alphavantage.co",
        requires_auth=True,
        env_key_var="ALPHA_VANTAGE_API_KEY",
        is_official_authority=False,
        default_timeout_seconds=20,
        default_rate_limit_per_minute=5,
        default_priority=15,
        doc_url="https://www.alphavantage.co/documentation",
        probe_endpoint_path=(
            "/query?function=CURRENCY_EXCHANGE_RATE&from_currency=USD"
            "&to_currency=BRL"
        ),
    ),
    ProviderId.FINNHUB: ProviderDefinition(
        id=ProviderId.FINNHUB,
        display_name="Finnhub Stock API",
        description=(
            "Cotacoes intraday em tempo real, status de mercado e perfis de ativos "
            "internacionais (US Stocks, ETFs)."
        ),
        capabilities=(
            ProviderCapability.QUOTES_INTRADAY,
            ProviderCapability.QUOTES_HISTORICAL,
        ),
        default_base_url="https://finnhub.io/api/v1",
        requires_auth=True,
        env_key_var="FINNHUB_API_KEY",
        is_official_authority=False,
        default_timeout_seconds=15,
        default_rate_limit_per_minute=60,
        default_priority=5,
        doc_url="https://finnhub.io/docs/api",
        probe_endpoint_path="/quote?symbol=AAPL",
    ),
    ProviderId.TIINGO: ProviderDefinition(
        id=ProviderId.TIINGO,
        display_name="Tiingo",
        description=(
            "Precos historicos de fechamento (EOD) auditados, ajustes por splits e "
            "proventos, IEX e dados de criptoativos/forex."
        ),
        capabilities=(
            ProviderCapability.QUOTES_HISTORICAL,
            ProviderCapability.QUOTES_INTRADAY,
            ProviderCapability.DIVIDENDS,
        ),
        default_base_url="https://api.tiingo.com",
        requires_auth=True,
        env_key_var="TIINGO_API_KEY",
        is_official_authority=False,
        default_timeout_seconds=20,
        default_rate_limit_per_minute=50,
        default_priority=6,
        doc_url="https://api.tiingo.com/documentation",
        probe_endpoint_path="/tiingo/daily/aapl",
    ),
    ProviderId.GEMINI: ProviderDefinition(
        id=ProviderId.GEMINI,
        display_name="Google Gemini",
        description=(
            "Google AI Studio (Gemini 2.5 Flash — plano gratuito disponível) "
            "para análise executiva da carteira, ativos e central de ajuda."
        ),
        capabilities=(ProviderCapability.LLM_SYNTHESIS,),
        default_base_url="https://generativelanguage.googleapis.com",
        requires_auth=True,
        env_key_var="GEMINI_API_KEY",
        is_official_authority=False,
        default_timeout_seconds=20,
        default_priority=50,
        doc_url="https://aistudio.google.com/apikey",
        probe_endpoint_path="/v1beta/models",
    ),
    ProviderId.GROQ: ProviderDefinition(
        id=ProviderId.GROQ,
        display_name="Groq (Llama 3.3)",
        description=(
            "Groq Cloud (Llama 3.3 70B — plano gratuito disponível e baixa latência) "
            "para análise executiva da carteira, ativos e central de ajuda."
        ),
        capabilities=(ProviderCapability.LLM_SYNTHESIS,),
        default_base_url="https://api.groq.com/openai/v1",
        requires_auth=True,
        env_key_var="GROQ_API_KEY",
        is_official_authority=False,
        default_timeout_seconds=20,
        default_priority=51,
        doc_url="https://console.groq.com/keys",
        probe_endpoint_path="/models",
    ),
    ProviderId.OPENAI: ProviderDefinition(
        id=ProviderId.OPENAI,
        display_name="OpenAI (GPT)",
        description=(
            "OpenAI API (GPT-4o mini / GPT-4.1 mini — cobrança por uso) "
            "para síntese analítica da carteira, ativos e central de ajuda."
        ),
        capabilities=(ProviderCapability.LLM_SYNTHESIS,),
        default_base_url="https://api.openai.com/v1",
        requires_auth=True,
        env_key_var="OPENAI_API_KEY",
        is_official_authority=False,
        default_timeout_seconds=20,
        default_priority=52,
        doc_url="https://platform.openai.com/api-keys",
        probe_endpoint_path="/models",
    ),
    ProviderId.OPENROUTER: ProviderDefinition(
        id=ProviderId.OPENROUTER,
        display_name="OpenRouter",
        description=(
            "Gateway unificado com modelos gratuitos e pagos (Llama, Gemini, DeepSeek) "
            "compatível com API OpenAI."
        ),
        capabilities=(ProviderCapability.LLM_SYNTHESIS,),
        default_base_url="https://openrouter.ai/api/v1",
        requires_auth=True,
        env_key_var="OPENROUTER_API_KEY",
        is_official_authority=False,
        default_timeout_seconds=25,
        default_priority=53,
        doc_url="https://openrouter.ai/keys",
        probe_endpoint_path="/models",
    ),
}

LLM_PROVIDER_IDS: tuple[ProviderId, ...] = (
    ProviderId.GEMINI,
    ProviderId.GROQ,
    ProviderId.OPENAI,
    ProviderId.OPENROUTER,
)

VALID_ACTIVE_LLM_PROVIDERS: frozenset[str] = frozenset(
    {"auto", "deterministic", *(p.value for p in LLM_PROVIDER_IDS)}
)

LLM_PROVIDER_METADATA: dict[ProviderId, dict[str, object]] = {
    ProviderId.GEMINI: {
        "pricing_tier": "free_tier",
        "env_model_var": "GEMINI_MODEL",
        "default_model": "gemini-2.5-flash",
        "available_models": [
            "gemini-2.5-flash",
            "gemini-2.5-flash-lite",
            "gemini-2.5-pro",
        ],
    },
    ProviderId.GROQ: {
        "pricing_tier": "free_tier",
        "env_model_var": "GROQ_MODEL",
        "default_model": "llama-3.3-70b-versatile",
        "available_models": [
            "llama-3.3-70b-versatile",
            "llama-3.1-8b-instant",
            "openai/gpt-oss-120b",
        ],
    },
    ProviderId.OPENAI: {
        "pricing_tier": "paid",
        "env_model_var": "OPENAI_MODEL",
        "default_model": "gpt-4o-mini",
        "available_models": [
            "gpt-4o-mini",
            "gpt-4.1-mini",
            "gpt-4o",
        ],
    },
    ProviderId.OPENROUTER: {
        "pricing_tier": "free_tier",
        "env_model_var": "OPENROUTER_MODEL",
        "default_model": "openrouter/free",
        "available_models": [
            "openrouter/free",
            "meta-llama/llama-3.3-70b-instruct:free",
            "deepseek/deepseek-chat-v3-0324:free",
            "google/gemini-2.0-flash-exp:free",
            "openai/gpt-4o-mini",
        ],
    },
}


def _get_cipher_suite() -> Fernet:
    """Deriva chave de 32 bytes para Fernet a partir de settings.SECRET_KEY."""
    raw_key = settings.SECRET_KEY.encode("utf-8")
    derived = hashlib.sha256(raw_key).digest()
    fernet_key = base64.urlsafe_b64encode(derived)
    return Fernet(fernet_key)


def encrypt_secret(plain_text: str | None) -> str | None:
    """Criptografa segredo de forma determinística e reversível."""
    if not plain_text or not plain_text.strip():
        return None
    cipher = _get_cipher_suite()
    return cipher.encrypt(plain_text.strip().encode("utf-8")).decode("utf-8")


def decrypt_secret(cipher_text: str | None) -> str | None:
    """Descriptografa segredo criptografado com a chave do sistema."""
    if not cipher_text or not cipher_text.strip():
        return None
    try:
        cipher = _get_cipher_suite()
        return cipher.decrypt(
            cipher_text.strip().encode("utf-8")
        ).decode("utf-8")
    except Exception:
        return None


def mask_secret(secret: str | None) -> str | None:
    """Retorna máscara segura do segredo para exibição (ex: 'br_****7f')."""
    if not secret:
        return None
    cleaned = secret.strip()
    length = len(cleaned)
    if length <= 4:
        return "****"
    if length <= 8:
        return f"{cleaned[:2]}****{cleaned[-2:]}"
    return f"{cleaned[:3]}****{cleaned[-3:]}"


_RUNTIME_KEY_OVERRIDES: dict[ProviderId, str] = {}
_RUNTIME_ENABLED_OVERRIDES: dict[ProviderId, bool] = {}
_RUNTIME_LLM_MODEL_OVERRIDES: dict[ProviderId, str] = {}
_RUNTIME_ACTIVE_LLM_PROVIDER: str = "auto"


def set_runtime_provider_key_override(
    provider_id: ProviderId | str,
    api_key: str | None,
) -> None:
    """Atualiza ou remove o override em mem?ria da API Key configurada no painel."""
    pid = ProviderId(provider_id)
    cleaned = api_key.strip() if api_key else ""
    if cleaned:
        _RUNTIME_KEY_OVERRIDES[pid] = cleaned
    else:
        _RUNTIME_KEY_OVERRIDES.pop(pid, None)


def set_runtime_provider_enabled_override(
    provider_id: ProviderId | str,
    is_enabled: bool | None,
) -> None:
    """Atualiza ou remove o estado habilitado em memória de um provedor."""
    pid = ProviderId(provider_id)
    if is_enabled is None:
        _RUNTIME_ENABLED_OVERRIDES.pop(pid, None)
    else:
        _RUNTIME_ENABLED_OVERRIDES[pid] = bool(is_enabled)


def is_runtime_provider_enabled(provider_id: ProviderId | str) -> bool:
    pid = ProviderId(provider_id)
    return _RUNTIME_ENABLED_OVERRIDES.get(pid, True)


def set_runtime_llm_model_override(
    provider_id: ProviderId | str,
    model: str | None,
) -> None:
    pid = ProviderId(provider_id)
    cleaned = model.strip() if model else ""
    if cleaned:
        _RUNTIME_LLM_MODEL_OVERRIDES[pid] = cleaned
    else:
        _RUNTIME_LLM_MODEL_OVERRIDES.pop(pid, None)


def get_runtime_llm_model(provider_id: ProviderId | str) -> str:
    pid = ProviderId(provider_id)
    override = _RUNTIME_LLM_MODEL_OVERRIDES.get(pid)
    if override:
        return override
    meta = LLM_PROVIDER_METADATA.get(pid, {})
    env_var = str(meta.get("env_model_var") or "")
    env_val = getattr(settings, env_var, None) if env_var else None
    if env_val and str(env_val).strip():
        return str(env_val).strip()
    return str(meta.get("default_model") or "")


def set_runtime_active_llm_provider(provider: str | None) -> None:
    global _RUNTIME_ACTIVE_LLM_PROVIDER
    cleaned = (provider or "auto").strip().lower()
    if cleaned in VALID_ACTIVE_LLM_PROVIDERS:
        _RUNTIME_ACTIVE_LLM_PROVIDER = cleaned
    else:
        _RUNTIME_ACTIVE_LLM_PROVIDER = "auto"


def get_runtime_active_llm_provider() -> str:
    return _RUNTIME_ACTIVE_LLM_PROVIDER


def clear_runtime_provider_key_overrides() -> None:
    """Limpa todos os overrides em memória (uso em testes/reload)."""
    global _RUNTIME_ACTIVE_LLM_PROVIDER
    _RUNTIME_KEY_OVERRIDES.clear()
    _RUNTIME_ENABLED_OVERRIDES.clear()
    _RUNTIME_LLM_MODEL_OVERRIDES.clear()
    _RUNTIME_ACTIVE_LLM_PROVIDER = "auto"


def get_runtime_provider_key(provider_id: ProviderId | str) -> str | None:
    """Resolve a API Key efetiva: override do painel (BD) -> fallback .env."""
    pid = ProviderId(provider_id)
    override = _RUNTIME_KEY_OVERRIDES.get(pid)
    if override:
        return override
    definition = PROVIDER_REGISTRY.get(pid)
    if not definition or not definition.env_key_var:
        return None
    env_val = getattr(settings, definition.env_key_var, None)
    cleaned = str(env_val).strip() if env_val else ""
    return cleaned or None
