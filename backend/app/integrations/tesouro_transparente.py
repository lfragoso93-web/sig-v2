"""Cliente do Tesouro Transparente/CKAN para preços históricos do Tesouro Direto.

A fonte oficial é consultada antes da BRAPI. O cliente descobre recursos CSV do
conjunto público de preços e taxas, normaliza nomes/vencimentos para o símbolo
canônico do SGI e devolve séries diárias por título.
"""
from __future__ import annotations

import csv
import io
import logging
import re
import unicodedata
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Iterable

import httpx

from app.integrations.http_resilience import resilient_get

logger = logging.getLogger(__name__)

_PACKAGE_ENDPOINTS = (
    "https://www.tesourotransparente.gov.br/ckan/api/3/action/package_show",
    "https://tesourotransparente.gov.br/ckan/api/3/action/package_show",
)
_DATASET_IDS = (
    "precos-e-taxas-dos-titulos-publicos-ofertados-no-tesouro-direto",
    "taxas-dos-titulos-ofertados-pelo-tesouro-direto",
)


def _resource_urls(payload: object) -> list[str]:
    if not isinstance(payload, dict):
        return []
    resources = ((payload.get("result") or {}).get("resources") or [])
    urls: list[str] = []
    for resource in resources:
        if not isinstance(resource, dict):
            continue
        fmt = str(resource.get("format") or "").lower()
        url = str(resource.get("url") or resource.get("download_url") or "").strip()
        if not url:
            continue
        if "csv" in fmt or ".csv" in url.lower():
            urls.append(url)
    return urls


async def discover_csv_resources(client: httpx.AsyncClient) -> list[str]:
    """Descobre recursos CSV oficiais, tolerando variações de host e slug."""
    for endpoint in _PACKAGE_ENDPOINTS:
        for dataset_id in _DATASET_IDS:
            try:
                response = await resilient_get(
                    client,
                    endpoint,
                    provider="tesouro_transparente",
                    params={"id": dataset_id},
                    timeout=25.0,
                )
                response.raise_for_status()
                urls = _resource_urls(response.json())
                if urls:
                    logger.info(
                        "[tesouro_transparente] dataset=%s recursos_csv=%d",
                        dataset_id,
                        len(urls),
                    )
                    return urls
            except Exception as exc:
                logger.info(
                    "[tesouro_transparente] package_show indisponivel endpoint=%s dataset=%s erro=%s",
                    endpoint,
                    dataset_id,
                    exc,
                )
    return []


def _first(row: dict[str, str], *names: str) -> str:
    normalized = {str(key).strip().lower(): value for key, value in row.items()}
    for name in names:
        value = normalized.get(name.strip().lower())
        if value not in (None, ""):
            return str(value).strip()
    return ""


def _normalize(value: str) -> str:
    raw = unicodedata.normalize("NFKD", value or "")
    raw = "".join(ch for ch in raw if not unicodedata.combining(ch))
    raw = raw.lower().replace("+", " mais ")
    raw = re.sub(r"[^a-z0-9]+", " ", raw)
    return re.sub(r"\s+", " ", raw).strip()


def _parse_date(value: str) -> datetime | None:
    raw = (value or "").strip()
    if not raw:
        return None
    for fmt in ("%d/%m/%Y", "%Y-%m-%d", "%d/%m/%y"):
        try:
            return datetime.strptime(raw[:10], fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def _commercial_year(title: str, maturity_dt: datetime) -> int:
    """Converte vencimento oficial no ano comercial exibido pelas corretoras.

    RendA+ paga renda por 20 anos: o vencimento oficial ocorre 19 anos depois do
    ano comercial. Educa+ paga por 5 anos: o vencimento ocorre 4 anos depois.
    """
    normalized = _normalize(title)
    if "renda" in normalized:
        return maturity_dt.year - 19 if maturity_dt.year >= 2049 else maturity_dt.year
    if "educa" in normalized:
        return maturity_dt.year - 4 if maturity_dt.year >= 2030 else maturity_dt.year
    return maturity_dt.year


def _legacy_maturity_symbol(title: str, maturity: str) -> str | None:
    """Retorna o símbolo antigo baseado no ano de vencimento, para migração."""
    normalized = _normalize(title)
    maturity_dt = _parse_date(maturity)
    if maturity_dt is None:
        return None
    if "renda" in normalized:
        return f"tesouro-renda-mais-{maturity_dt.year}"
    if "educa" in normalized:
        return f"tesouro-educa-mais-{maturity_dt.year}"
    return None


def _canonical_symbol(title: str, maturity: str) -> str | None:
    from app.integrations.brapi_treasury import canonical_treasury_symbol_from_text

    combined = f"{title or ''} {maturity or ''}".strip()
    canonical = canonical_treasury_symbol_from_text(combined)
    if canonical:
        return canonical

    normalized = _normalize(title)
    maturity_dt = _parse_date(maturity)
    if maturity_dt is None:
        return None

    if "renda" in normalized:
        return f"tesouro-renda-mais-{_commercial_year(title, maturity_dt)}"
    if "educa" in normalized:
        return f"tesouro-educa-mais-{_commercial_year(title, maturity_dt)}"

    suffix = maturity_dt.strftime("%d%m%Y")
    has_coupon = "juros semestrais" in normalized
    if "selic" in normalized:
        return f"tesouro-selic-{suffix}"
    if "prefixado" in normalized:
        base = "tesouro-prefixado-com-juros-semestrais" if has_coupon else "tesouro-prefixado"
        return f"{base}-{suffix}"
    if "ipca" in normalized:
        base = "tesouro-ipca-com-juros-semestrais" if has_coupon else "tesouro-ipca"
        return f"{base}-{suffix}"
    if "igp m" in normalized or "igpm" in normalized:
        base = "tesouro-igpm-com-juros-semestrais" if has_coupon else "tesouro-igpm"
        return f"{base}-{suffix}"
    return None


def _parse_decimal(value: str) -> float | None:
    raw = (value or "").strip().replace("R$", "").replace(" ", "")
    if not raw:
        return None
    if "," in raw:
        raw = raw.replace(".", "").replace(",", ".")
    try:
        parsed = Decimal(raw)
    except InvalidOperation:
        return None
    return float(parsed) if parsed > 0 else None


def _rate_from_row(row: dict[str, str]) -> float | None:
    for field in (
        "Taxa Compra Manha",
        "Taxa Compra Manhã",
        "Taxa Base Manha",
        "Taxa Base Manhã",
        "Taxa Venda Manha",
        "Taxa Venda Manhã",
        "Taxa Compra Tarde",
        "Taxa Base Tarde",
        "Taxa Venda Tarde",
        "Taxa",
    ):
        rate = _parse_decimal(_first(row, field))
        if rate is not None:
            return rate
    return None


def parse_history_csv(
    text: str,
    symbols: Iterable[str] | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
) -> dict[str, list[tuple[datetime, float, float | None]]]:
    """Converte um recurso CSV oficial em séries diárias por símbolo canônico."""
    sample = text[:8192]
    delimiter = ";" if sample.count(";") >= sample.count(",") else ","
    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    selected = {str(symbol).strip().lower() for symbol in symbols or [] if symbol}
    output: dict[str, dict[datetime, tuple[float, float | None]]] = {}

    for row in reader:
        title = _first(row, "Tipo Titulo", "Tipo Título", "Titulo", "Título", "Nome")
        maturity = _first(row, "Data Vencimento", "Vencimento")
        symbol = _canonical_symbol(title, maturity)
        if not symbol:
            continue
        symbol = symbol.lower()
        if selected and symbol not in selected:
            continue

        dt = _parse_date(_first(row, "Data Base", "Data", "Data Referencia", "Data Referência"))
        if dt is None:
            continue
        day = dt.date()
        if start_date and day < start_date:
            continue
        if end_date and day > end_date:
            continue

        price = None
        for field in (
            "PU Compra Manha",
            "PU Compra Manhã",
            "PU Base Manha",
            "PU Base Manhã",
            "PU Venda Manha",
            "PU Venda Manhã",
            "PU Compra Tarde",
            "PU Base Tarde",
            "PU Venda Tarde",
            "Preco Unitario",
            "Preço Unitário",
        ):
            price = _parse_decimal(_first(row, field))
            if price is not None:
                break
        if price is None:
            continue
        output.setdefault(symbol, {})[dt] = (price, _rate_from_row(row))

    return {
        symbol: [
            (timestamp, price, rate)
            for timestamp, (price, rate) in sorted(rows.items(), key=lambda item: item[0])
        ]
        for symbol, rows in output.items()
    }


def parse_quote_csv(
    text: str,
    symbol: str,
    target_date: date,
) -> tuple[datetime, float, float | None] | None:
    """Retorna PU e taxa oficial de um titulo na data alvo, quando disponivel."""
    sample = text[:8192]
    delimiter = ";" if sample.count(";") >= sample.count(",") else ","
    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    wanted = str(symbol or "").strip().lower()
    best: tuple[datetime, float, float | None] | None = None

    for row in reader:
        title = _first(row, "Tipo Titulo", "Tipo Título", "Titulo", "Título", "Nome")
        maturity = _first(row, "Data Vencimento", "Vencimento")
        row_symbol = _canonical_symbol(title, maturity)
        if not row_symbol or row_symbol.lower() != wanted:
            continue

        dt = _parse_date(_first(row, "Data Base", "Data", "Data Referencia", "Data Referência"))
        if dt is None or dt.date() > target_date:
            continue

        price = None
        for field in (
            "PU Compra Manha",
            "PU Compra Manhã",
            "PU Base Manha",
            "PU Base Manhã",
            "PU Venda Manha",
            "PU Venda Manhã",
            "PU Compra Tarde",
            "PU Base Tarde",
            "PU Venda Tarde",
            "Preco Unitario",
            "Preço Unitário",
        ):
            price = _parse_decimal(_first(row, field))
            if price is not None:
                break
        if price is None:
            continue

        candidate = (dt, price, _rate_from_row(row))
        if best is None or candidate[0] > best[0]:
            best = candidate

    return best


async def fetch_official_treasury_history(
    symbols: Iterable[str],
    start_date: date,
    end_date: date,
) -> dict[str, list[tuple[datetime, float, float | None]]]:
    """Busca histórico oficial do Tesouro Transparente para os símbolos pedidos."""
    selected = sorted({str(symbol).strip().lower() for symbol in symbols if symbol})
    output: dict[str, list[tuple[datetime, float, float | None]]] = {symbol: [] for symbol in selected}
    if not selected:
        return output

    async with httpx.AsyncClient(timeout=60.0, follow_redirects=True) as client:
        resources = await discover_csv_resources(client)
        for url in resources:
            try:
                response = await resilient_get(
                    client,
                    url,
                    provider="tesouro_transparente",
                    timeout=90.0,
                )
                response.raise_for_status()
                parsed = parse_history_csv(
                    response.text,
                    symbols=selected,
                    start_date=start_date,
                    end_date=end_date,
                )
            except Exception as exc:
                logger.info("[tesouro_transparente] falha ao ler recurso=%s erro=%s", url, exc)
                continue

            for symbol, rows in parsed.items():
                if rows:
                    output[symbol] = rows
            if all(output.get(symbol) for symbol in selected):
                break

    covered = sum(1 for rows in output.values() if rows)
    logger.info(
        "[tesouro_transparente] historico concluido requested=%d covered=%d",
        len(selected),
        covered,
    )
    return output


async def fetch_official_treasury_quote(
    symbol: str,
    target_date: date,
) -> tuple[datetime, float, float | None] | None:
    """Busca PU e taxa oficial em ou antes da data alvo para um titulo."""
    wanted = str(symbol or "").strip().lower()
    if not wanted:
        return None

    async with httpx.AsyncClient(timeout=60.0, follow_redirects=True) as client:
        resources = await discover_csv_resources(client)
        best: tuple[datetime, float, float | None] | None = None
        for url in resources:
            try:
                response = await resilient_get(
                    client,
                    url,
                    provider="tesouro_transparente",
                    timeout=90.0,
                )
                response.raise_for_status()
                parsed = parse_quote_csv(response.text, wanted, target_date)
            except Exception as exc:
                logger.info("[tesouro_transparente] falha quote recurso=%s erro=%s", url, exc)
                continue
            if parsed is not None and (best is None or parsed[0] > best[0]):
                best = parsed
                if parsed[0].date() == target_date:
                    break
    return best
