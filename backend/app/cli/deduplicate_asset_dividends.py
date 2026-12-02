"""CLI operacional para auditoria e limpeza de proventos duplicados em `asset_dividends`.

Padrão seguro (read-only / dry-run): apenas lista os achados sem alterar o banco.
Passe ``--apply`` para executar a limpeza canônica de forma transacional.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from typing import Sequence

from app.core.database import AsyncSessionLocal
from app.services.dividend_deduplication_service import cleanup_duplicate_dividends


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Audita e remove proventos duplicados em asset_dividends (dry-run por padrão)."
    )
    parser.add_argument(
        "--ticker",
        default=None,
        help="Opcional: restringir a um ticker específico (ex.: WEGE3).",
    )
    parser.add_argument(
        "--sample-limit",
        type=int,
        default=40,
        help="Número máximo de amostras detalhadas no relatório JSON.",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Aplica efetivamente a deduplicação no banco (sem esta flag roda em dry-run).",
    )
    return parser.parse_args(argv)


async def _run(args: argparse.Namespace) -> dict:
    async with AsyncSessionLocal() as db:
        return await cleanup_duplicate_dividends(
            db,
            dry_run=not args.apply,
            ticker=args.ticker,
            sample_limit=args.sample_limit,
        )


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv)
    report = asyncio.run(_run(args))
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
