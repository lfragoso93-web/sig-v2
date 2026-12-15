from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from app.services.llm_synthesis_client import (
    LlmSynthesisClient,
    _LLM_TELEMETRY_REDIS_KEY,
)


def test_connectors_use_http_resilience() -> None:
    for rel in [
        "app/integrations/bcb_sgs.py",
        "app/integrations/tesouro_transparente.py",
        "app/integrations/b3_cotahist.py",
    ]:
        src = Path(rel).read_text(encoding="utf-8")
        assert "resilient_get" in src, f"{rel} deve usar resilient_get"


def test_postgres_compose_tuning_applied() -> None:
    compose = (Path(__file__).resolve().parents[2] / "docker-compose.yml").read_text(
        encoding="utf-8"
    )
    assert '"shared_buffers=256MB"' in compose
    assert '"work_mem=8MB"' in compose


@pytest.mark.asyncio
async def test_llm_telemetry_persists_and_reads_from_redis(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store: dict[str, dict[bytes, bytes]] = {}

    class _FakeRedis:
        async def hincrby(self, key: str, field: str, amount: int) -> None:
            bucket = store.setdefault(key, {})
            cur = int(bucket.get(field.encode(), b"0").decode())
            bucket[field.encode()] = str(cur + amount).encode()

        async def hincrbyfloat(self, key: str, field: str, amount: float) -> None:
            bucket = store.setdefault(key, {})
            cur = float(bucket.get(field.encode(), b"0.0").decode())
            bucket[field.encode()] = str(cur + amount).encode()

        async def hset(self, key: str, mapping: dict[str, str]) -> None:
            bucket = store.setdefault(key, {})
            for f, v in mapping.items():
                bucket[f.encode()] = str(v).encode()

        async def expire(self, _key: str, _ttl: int) -> None:
            return None

        async def hgetall(self, key: str) -> dict[bytes, bytes]:
            return dict(store.get(key, {}))

    fake_redis = _FakeRedis()
    monkeypatch.setattr(
        "app.services.llm_synthesis_client.get_redis",
        AsyncMock(return_value=fake_redis),
    )

    writer = LlmSynthesisClient()
    await writer._record_error_async("groq", "HTTP 429")
    await writer._persist_telemetry_update(
        inc_int={"total_calls": 3, "cache_hits": 1, "successes": 2},
        inc_float={"total_latency_ms": 500.0},
        set_str={
            "last_success_provider": "gemini",
            "last_success_model": "gemini-2.5-flash",
            "last_success_at": "2026-12-15T10:00:00+00:00",
        },
    )

    # Nova instância (simulando restart ou outro worker) lê do Redis
    reader = LlmSynthesisClient()
    snap = await reader.get_telemetry_snapshot_async()
    assert _LLM_TELEMETRY_REDIS_KEY in store
    assert snap["total_calls"] == 3
    assert snap["cache_hits"] == 1
    assert snap["successes"] == 2
    assert snap["avg_latency_ms"] == 250.0
    assert snap["errors_by_provider"] == {"groq": 1}
    assert snap["last_error_by_provider"] == {"groq": "HTTP 429"}
    assert snap["last_success_provider"] == "gemini"
    assert snap["last_success_model"] == "gemini-2.5-flash"

    # Sem Redis -> fallback em memória
    monkeypatch.setattr(
        "app.services.llm_synthesis_client.get_redis",
        AsyncMock(return_value=None),
    )
    fallback_snap = await reader.get_telemetry_snapshot_async()
    assert fallback_snap["total_calls"] == 0
