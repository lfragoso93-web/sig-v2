from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials

from app.core.deps import get_current_user
from app.core.security import create_access_token, monotonic_timestamp
from app.core.token_blacklist import is_token_revoked_by_cutoff


def test_is_token_revoked_by_cutoff_handles_null_and_boundaries() -> None:
    assert is_token_revoked_by_cutoff({"iat_ts": 100.0}, None) is False
    assert is_token_revoked_by_cutoff({"iat_ts": 100.0}, 100.0) is True
    assert is_token_revoked_by_cutoff({"iat_ts": 99.5}, 100.0) is True
    assert is_token_revoked_by_cutoff({"iat_ts": 100.1}, 100.0) is False


@pytest.mark.asyncio
async def test_get_current_user_enforces_db_tokens_valid_after_without_redis(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Simula Redis indisponivel/reiniciado (blacklist em memoria/Redis vazia)
    monkeypatch.setattr("app.core.deps.is_blacklisted", AsyncMock(return_value=False))
    monkeypatch.setattr(
        "app.core.deps.is_user_session_revoked", AsyncMock(return_value=False)
    )

    old_token = create_access_token(subject="42")
    cutoff = monotonic_timestamp()
    new_token = create_access_token(subject="42")

    user_obj = SimpleNamespace(
        id=42,
        is_active=True,
        tokens_valid_after=cutoff,
    )
    db = AsyncMock()
    db_result = MagicMock()
    db_result.scalar_one_or_none.return_value = user_obj
    db.execute.return_value = db_result

    # Token antigo (antes de cutoff) deve ser rejeitado com 401 mesmo sem Redis
    with pytest.raises(HTTPException) as exc_info:
        await get_current_user(
            credentials=HTTPAuthorizationCredentials(
                scheme="Bearer", credentials=old_token
            ),
            db=db,
        )
    assert exc_info.value.status_code == 401

    # Token emitido depois de cutoff deve ser aceito normalmente
    resolved = await get_current_user(
        credentials=HTTPAuthorizationCredentials(
            scheme="Bearer", credentials=new_token
        ),
        db=db,
    )
    assert resolved.id == 42
