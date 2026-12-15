from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from starlette.requests import Request

from app.core.config import Settings
from app.core.database import Base
from app.models.asset import Asset, AssetType
from app.routers import public_assets, treasury


def test_treasury_route_has_no_duplicated_portfolios_prefix() -> None:
    assert treasury.router.prefix == "/{portfolio_id}/treasury"
    route_paths = {route.path for route in treasury.router.routes if hasattr(route, "path")}
    assert "/{portfolio_id}/treasury" in route_paths
    main_src = Path("app/main.py").read_text(encoding="utf-8")
    assert 'app.include_router(treasury.router,        prefix=f"{PREFIX}/portfolios"' in main_src


def test_default_access_token_ttl_hardened() -> None:
    assert Settings.model_fields["ACCESS_TOKEN_EXPIRE_MINUTES"].default == 30


def test_oci_compose_migration_target_matches_perf_indexes_head() -> None:
    compose = (Path(__file__).resolve().parents[2] / "docker-compose.oci.yml").read_text(
        encoding="utf-8"
    )
    assert 'RUNTIME_MIGRATION_TARGET: "20261215_user_tokens_valid_after"' in compose


def test_expensive_endpoints_have_rate_limit_decorators() -> None:
    rec_src = Path("app/routers/recommended_portfolios.py").read_text(encoding="utf-8")
    irpf_src = Path("app/routers/irpf.py").read_text(encoding="utf-8")
    assert '@limiter.limit("15/minute")' in rec_src
    assert irpf_src.count('@limiter.limit("15/minute")') >= 2


@pytest.mark.asyncio
async def test_public_assets_search_places_exact_ticker_match_first(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _no_cache_get(_key: str):
        return None

    async def _no_cache_set(_key: str, _value: object, ttl: int = 0) -> None:
        return None

    monkeypatch.setattr(public_assets, "cache_get", _no_cache_get)
    monkeypatch.setattr(public_assets, "cache_set", _no_cache_set)

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(
        engine, class_=AsyncSession, expire_on_commit=False
    )
    async with session_factory() as db:
        db.add_all(
            [
                Asset(
                    ticker="APETR4",
                    name="Outro Ativo PETR4",
                    asset_type=AssetType.ACAO,
                    currency="BRL",
                ),
                Asset(
                    ticker="PETR4F",
                    name="Petrobras Fracionario",
                    asset_type=AssetType.ACAO,
                    currency="BRL",
                ),
                Asset(
                    ticker="PETR4",
                    name="Petrobras PN",
                    asset_type=AssetType.ACAO,
                    currency="BRL",
                ),
            ]
        )
        await db.commit()

        req = Request(
            {
                "type": "http",
                "method": "GET",
                "path": "/api/v1/public/assets/search",
                "headers": [],
                "client": ("127.0.0.1", 12345),
            }
        )

        items = await public_assets.public_search_assets(
            request=req,
            q="PETR4",
            asset_type=None,
            limit=10,
            db=db,
        )

    await engine.dispose()
    tickers = [item["ticker"] for item in items]
    assert tickers[0] == "PETR4"
    assert tickers[1] == "PETR4F"
