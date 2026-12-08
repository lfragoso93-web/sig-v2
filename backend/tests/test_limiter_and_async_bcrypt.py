from types import SimpleNamespace

import pytest

from app.core.limiter import get_client_ip, limiter
from app.core.security import hash_password_async, verify_password_async


def _make_request(client_host: str, headers: dict[str, str] | None = None):
    return SimpleNamespace(
        client=SimpleNamespace(host=client_host),
        headers=headers or {},
    )


def test_get_client_ip_trusts_proxy_headers_only_from_internal_proxy() -> None:
    trusted_req = _make_request(
        "172.18.0.5",
        {"CF-Connecting-IP": "198.51.100.42", "X-Forwarded-For": "203.0.113.9"},
    )
    assert get_client_ip(trusted_req) == "198.51.100.42"

    untrusted_req = _make_request(
        "198.51.100.77",
        {"CF-Connecting-IP": "1.2.3.4", "X-Forwarded-For": "5.6.7.8"},
    )
    assert get_client_ip(untrusted_req) == "198.51.100.77"


def test_limiter_enables_in_memory_fallback() -> None:
    assert limiter._in_memory_fallback_enabled is True


@pytest.mark.asyncio
async def test_async_bcrypt_helpers_roundtrip() -> None:
    hashed = await hash_password_async("SgiTest#2026")
    assert await verify_password_async("SgiTest#2026", hashed) is True
    assert await verify_password_async("wrong-password", hashed) is False
