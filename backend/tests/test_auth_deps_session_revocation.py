import time
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials

from app.core.deps import get_current_user
from app.core.security import create_access_token, decode_token
from app.core.token_blacklist import blacklist_token, revoke_user_sessions


def _mock_db_with_user(user_id: int, is_active: bool = True) -> AsyncMock:
    user = SimpleNamespace(id=user_id, is_active=is_active)
    scalar_result = SimpleNamespace(scalar_one_or_none=lambda: user)
    db = AsyncMock()
    db.execute = AsyncMock(return_value=scalar_result)
    return db


@pytest.mark.asyncio
async def test_get_current_user_rejects_malformed_sub_without_500() -> None:
    token = create_access_token(subject="not-an-integer")
    creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)
    db = _mock_db_with_user(1)

    with pytest.raises(HTTPException) as exc:
        await get_current_user(credentials=creds, db=db)

    assert exc.value.status_code == 401
    db.execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_get_current_user_rejects_blacklisted_jti() -> None:
    token = create_access_token(subject="900101")
    payload = decode_token(token)
    assert payload is not None
    await blacklist_token(payload["jti"], time.time() + 300)

    creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)
    db = _mock_db_with_user(900101)

    with pytest.raises(HTTPException) as exc:
        await get_current_user(credentials=creds, db=db)

    assert exc.value.status_code == 401
    db.execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_get_current_user_rejects_revoked_user_session_and_accepts_fresh_token() -> None:
    old_token = create_access_token(subject="900102")
    await revoke_user_sessions(900102)
    fresh_token = create_access_token(subject="900102")

    db = _mock_db_with_user(900102)
    old_creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials=old_token)
    with pytest.raises(HTTPException) as exc:
        await get_current_user(credentials=old_creds, db=db)
    assert exc.value.status_code == 401
    db.execute.assert_not_awaited()

    fresh_creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials=fresh_token)
    user = await get_current_user(credentials=fresh_creds, db=db)
    assert user.id == 900102
