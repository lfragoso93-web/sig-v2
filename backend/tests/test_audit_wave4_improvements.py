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


@pytest.mark.asyncio
async def test_change_password_commits_new_hash_before_revoking_sessions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from starlette.requests import Request
    from app.routers.users import change_my_password
    from app.schemas.user import UserPasswordUpdate

    events: list[str] = []

    async def fake_commit() -> None:
        events.append("commit")

    async def fake_execute(_stmt) -> None:
        events.append("execute")

    async def fake_revoke(_user_id: int) -> float:
        events.append("revoke")
        return 12345.6

    monkeypatch.setattr(
        "app.routers.users.verify_password_async", AsyncMock(return_value=True)
    )
    monkeypatch.setattr(
        "app.routers.users.hash_password_async", AsyncMock(return_value="new-hash")
    )
    monkeypatch.setattr("app.routers.users.revoke_user_sessions", fake_revoke)
    monkeypatch.setattr(
        "app.routers.users.AuditLogService.log_action", AsyncMock(return_value=None)
    )
    monkeypatch.setattr(
        "app.routers.users.send_password_changed_email", AsyncMock(return_value=None)
    )

    db = AsyncMock()
    db.commit.side_effect = fake_commit
    db.execute.side_effect = fake_execute

    current_user = SimpleNamespace(
        id=7,
        email="user@example.com",
        name="User",
        hashed_password="old-hash",
    )
    req = Request(
        {
            "type": "http",
            "method": "PATCH",
            "path": "/api/users/me/password",
            "headers": [],
            "client": ("127.0.0.1", 1234),
        }
    )
    payload = UserPasswordUpdate(
        current_password="OldPassword!987",
        new_password="K9#mP2xQ!vR7",
    )

    await change_my_password(
        request=req, data=payload, db=db, current_user=current_user
    )

    # Primeiro commit torna a nova senha visivel antes de marcar o cutoff de revogacao
    assert events == ["commit", "revoke", "execute", "commit"]
