"""Integracao Tiingo API.

Endpoints utilizados:
  /iex/{ticker} - Cotacao em tempo real/IEX (last, tngoLast, prevClose)
  /tiingo/daily/{ticker}/prices - Precos historicos auditados EOD (adjClose, close)

Plano gratuito:
  - 500 chamadas por dia (50 req/hora).
  - Rate limiter dedicado: tiingo_limiter.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Optional

import httpx

from app.core.log_safety import sanitize_log_value
from app.core.provider_registry import ProviderId, get_runtime_provider_key
from app.core.rate_limiter import tiingo_limiter
from app.integrations.http_resilience import resilient_get

logger = logging.getLogger(__name__)

_BASE_URL = "https://api.tiingo.com"
_TIMEOUT = 15.0
_TIINGO_RETRY_STATUSES = frozenset({500, 502, 503, 504})


def _api_key() -> Optional[str]:
    return get_runtime_provider_key(ProviderId.TIINGO)


def _is_configured() -> bool:
    key = _api_key()
    return bool(key and key.strip())


async def fetch_tiingo_quote(ticker: str) -> Optional[float]:
    """Retorna o preco atual ou fechamento recente de um ativo internacional via Tiingo.

    Tenta primeiramente a cotacao em tempo real IEX; caso nao disponivel (ex: fora
    do horario de pregao), consulta o ultimo fechamento ajustado diario.
    Retorna None se a chave nao estiver configurada ou se o ticker nao existir.
    """
    if not _is_configured():
        logger.debug("[tiingo] TIINGO_API_KEY nao configurada — pulando")
        return None

    clean_ticker = (ticker or "").strip().lower()
    if not clean_ticker:
        return None

    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Token {_api_key()}",
    }

    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            # 1. Tentar cotacao IEX
            iex_url = f"{_BASE_URL}/iex/{clean_ticker}"
            resp = await resilient_get(
                client,
                iex_url,
                provider="tiingo",
                retry_statuses=_TIINGO_RETRY_STATUSES,
                before_retry=tiingo_limiter.acquire,
                headers=headers,
            )
            if resp.status_code == 200:
                data = resp.json()
                if isinstance(data, list) and data:
                    item = data[0]
                    last = item.get("last") or item.get("tngoLast") or item.get("prevClose")
                    if last is not None and isinstance(last, (int, float)) and last > 0:
                        return float(last)
                elif isinstance(data, dict):
                    last = data.get("last") or data.get("tngoLast") or data.get("prevClose")
                    if last is not None and isinstance(last, (int, float)) and last > 0:
                        return float(last)

            # 2. Fallback para fechamento diario EOD
            daily_url = f"{_BASE_URL}/tiingo/daily/{clean_ticker}/prices"
            params = {"sort": "-date", "columns": "adjClose,close"}
            resp_daily = await resilient_get(
                client,
                daily_url,
                provider="tiingo",
                retry_statuses=_TIINGO_RETRY_STATUSES,
                before_retry=tiingo_limiter.acquire,
                headers=headers,
                params=params,
            )
            if resp_daily.status_code == 200:
                daily_data = resp_daily.json()
                if isinstance(daily_data, list) and daily_data:
                    first_bar = daily_data[0]
                    price = first_bar.get("adjClose") or first_bar.get("close")
                    if price is not None and isinstance(price, (int, float)) and price > 0:
                        return float(price)
    except Exception as exc:
        logger.warning(
            "[tiingo] Erro ao consultar cotacao de %s: %s",
            sanitize_log_value(clean_ticker),
            sanitize_log_value(exc),
        )
    return None


_SAFE_TIINGO_TICKER_RE = re.compile(r"^[A-Za-z0-9^.-]{1,32}\Z")


async def fetch_tiingo_history(
    ticker: str,
    date_from: str,
    date_to: Optional[str] = None,
) -> list[tuple[datetime, float]]:
    """Busca série histórica diária (EOD) auditada para um ativo internacional via Tiingo.

    Retorna lista de (timestamp_utc, close_price) ordenada por data crescente.
    Prioriza adjClose (ajustado por splits e proventos) com fallback para close.
    """
    if not _is_configured():
        logger.debug("[tiingo] TIINGO_API_KEY nao configurada — pulando historico")
        return []

    clean_ticker = (ticker or "").strip().lower()
    if not clean_ticker or not _SAFE_TIINGO_TICKER_RE.fullmatch(clean_ticker):
        return []

    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Token {_api_key()}",
    }

    params: dict[str, str] = {
        "startDate": date_from[:10],
        "columns": "date,adjClose,close",
        "sort": "date",
    }
    if date_to:
        params["endDate"] = date_to[:10]

    daily_url = f"{_BASE_URL}/tiingo/daily/{clean_ticker}/prices"

    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            resp = await resilient_get(
                client,
                daily_url,
                provider="tiingo",
                retry_statuses=_TIINGO_RETRY_STATUSES,
                before_retry=tiingo_limiter.acquire,
                headers=headers,
                params=params,
            )
            if resp.status_code in (404, 400):
                return []
            if resp.status_code == 429:
                logger.warning("[tiingo] Limite de requisicoes excedido (HTTP 429)")
                return []
            resp.raise_for_status()
            data = resp.json()

            if not isinstance(data, list):
                return []

            rows: list[tuple[datetime, float]] = []
            for item in data:
                if not isinstance(item, dict):
                    continue
                date_str = item.get("date")
                if not date_str:
                    continue
                price = item.get("adjClose") or item.get("close")
                if price is None or not isinstance(price, (int, float)) or price <= 0:
                    continue

                d_part = str(date_str)[:10]
                dt = datetime(
                    int(d_part[:4]),
                    int(d_part[5:7]),
                    int(d_part[8:10]),
                    tzinfo=timezone.utc,
                )
                rows.append((dt, float(price)))

            return rows
    except Exception as exc:
        logger.warning(
            "[tiingo] Erro ao consultar historico de %s: %s",
            sanitize_log_value(clean_ticker),
            sanitize_log_value(exc),
        )
        return []
