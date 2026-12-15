from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.database import get_db
from app.core.security import decode_token
from app.core.token_blacklist import (
    is_blacklisted,
    is_token_revoked_by_cutoff,
    is_user_session_revoked,
)
from app.models.user import User
from sqlalchemy import select

# HTTPBearer lê o header Authorization: Bearer <token> diretamente,
# sem depender do fluxo OAuth2 form-data. Funciona no Swagger (HTTPBearer scheme)
# e em qualquer cliente que mande o header manualmente.
# auto_error=False permite retornar 401 customizado em vez do default do FastAPI.
_bearer = HTTPBearer(auto_error=False)


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: AsyncSession = Depends(get_db),
) -> User:
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Token inválido ou expirado",
        headers={"WWW-Authenticate": "Bearer"},
    )

    if not credentials or not credentials.credentials:
        raise credentials_exception

    payload = decode_token(credentials.credentials)
    if not payload or payload.get("type") != "access":
        raise credentials_exception

    raw_user_id = payload.get("sub")
    if not raw_user_id:
        raise credentials_exception

    try:
        user_id = int(raw_user_id)
    except (TypeError, ValueError):
        raise credentials_exception

    jti = payload.get("jti")
    if jti and await is_blacklisted(str(jti)):
        raise credentials_exception

    if await is_user_session_revoked(user_id, payload):
        raise credentials_exception

    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user or not user.is_active:
        raise credentials_exception
    if is_token_revoked_by_cutoff(payload, getattr(user, "tokens_valid_after", None)):
        raise credentials_exception
    return user
