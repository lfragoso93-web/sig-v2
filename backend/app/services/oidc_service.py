"""Integracao OIDC (SSO do Ecossistema) para o SGI v2.

Preserva 100% dos usuarios, carteiras e MFA TOTP existentes fazendo o vinculo
pelo e-mail (case-insensitive) e trocando sessoes via codigo efemero no Redis.
"""

import base64
from datetime import timedelta
import hashlib
import hmac
import json
import secrets
from urllib.parse import urlencode, urlsplit

import httpx
import jwt
from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache import get_redis
from app.core.config import settings
from app.core.security import (
    create_access_token,
    create_refresh_token,
    hash_password_async,
)
from app.models.user import User, UserRole
from app.schemas.auth import TokenResponse

OIDC_STATE_PREFIX = "sgi:oidc:state:"
OIDC_EXCHANGE_PREFIX = "sgi:oidc:exchange:"
OIDC_NONCE_COOKIE = "sgi_oidc_nonce"
OIDC_STATE_TTL = 300
OIDC_EXCHANGE_TTL = 60


def is_oidc_enabled() -> bool:
    return bool(
        settings.OIDC_ISSUER_URL
        and settings.OIDC_CLIENT_ID
        and settings.OIDC_CLIENT_SECRET
        and settings.OIDC_REDIRECT_URI
    )


def _origin(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}"


def _pkce_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


async def build_oidc_login_url() -> tuple[str, str]:
    if not is_oidc_enabled():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Autenticacao SSO do ecossistema nao configurada.",
        )

    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(48)
    login_nonce = secrets.token_urlsafe(32)
    challenge = _pkce_challenge(verifier)

    redis = await get_redis()
    await redis.setex(
        f"{OIDC_STATE_PREFIX}{state}",
        OIDC_STATE_TTL,
        json.dumps({"code_verifier": verifier, "login_nonce": login_nonce}),
    )

    authorize_url = f"{_origin(settings.OIDC_ISSUER_URL or '')}/application/o/authorize/"
    params = urlencode(
        {
            "response_type": "code",
            "client_id": settings.OIDC_CLIENT_ID,
            "redirect_uri": settings.OIDC_REDIRECT_URI,
            "scope": "openid profile email",
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
    )
    return f"{authorize_url}?{params}", login_nonce


async def handle_oidc_callback(
    db: AsyncSession,
    code: str,
    state: str,
    login_nonce: str | None,
) -> str:
    """Valida callback OIDC, vincula/cria User preservando dados e retorna exchange_code efemero."""
    if not is_oidc_enabled():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Autenticacao SSO nao configurada.",
        )

    redis = await get_redis()
    state_key = f"{OIDC_STATE_PREFIX}{state}"
    raw_state = await redis.getdel(state_key)
    if not raw_state:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Estado de autenticacao invalido ou expirado.",
        )

    state_data = json.loads(raw_state)
    expected_nonce = str(state_data.get("login_nonce") or "")
    if not login_nonce or not expected_nonce or not hmac.compare_digest(login_nonce, expected_nonce):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Sessao de navegador invalida para concluir o login.",
        )

    verifier = state_data["code_verifier"]
    internal_issuer = settings.OIDC_INTERNAL_ISSUER_URL or settings.OIDC_ISSUER_URL or ""
    public_host = urlsplit(settings.OIDC_ISSUER_URL or "").netloc
    token_url = f"{_origin(internal_issuer)}/application/o/token/"
    jwks_url = f"{internal_issuer.rstrip('/')}/jwks/"

    async with httpx.AsyncClient(timeout=15.0) as client:
        token_resp = await client.post(
            token_url,
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": settings.OIDC_REDIRECT_URI,
                "client_id": settings.OIDC_CLIENT_ID,
                "client_secret": settings.OIDC_CLIENT_SECRET,
                "code_verifier": verifier,
            },
            headers={"Host": public_host, "X-Forwarded-Proto": "https"},
        )
        if token_resp.status_code != 200:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Falha ao validar codigo de autenticacao.",
            )
        tokens = token_resp.json()

        jwks_resp = await client.get(
            jwks_url,
            headers={"Host": public_host, "X-Forwarded-Proto": "https"},
        )
        if jwks_resp.status_code != 200:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Falha ao obter chaves publicas do provedor.",
            )
        jwks_data = jwks_resp.json()

    id_token = tokens.get("id_token")
    if not id_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token de identidade ausente.",
        )

    try:
        header = jwt.get_unverified_header(id_token)
        kid = header.get("kid")
        jwk_key = next(
            (k for k in jwks_data.get("keys", []) if not kid or k.get("kid") == kid),
            None,
        )
        if not jwk_key:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Chave publica OIDC nao encontrada.",
            )
        public_key = jwt.PyJWK.from_dict(jwk_key).key
        claims = jwt.decode(
            id_token,
            key=public_key,
            algorithms=["RS256", "ES256", "EdDSA"],
            audience=settings.OIDC_CLIENT_ID,
            issuer=settings.OIDC_ISSUER_URL,
        )
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token OIDC invalido.",
        ) from exc

    email = str(claims.get("email") or "").strip().lower()
    if not email:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A conta autenticada nao possui e-mail configurado.",
        )
    if claims.get("email_verified") is not True:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="O e-mail da conta precisa estar verificado para acessar o SGI.",
        )

    # Vincula ao usuario existente pelo e-mail (zero perda de carteiras/historico!)
    user = (
        await db.execute(select(User).where(func.lower(User.email) == email))
    ).scalar_one_or_none()

    if user is None:
        display_name = (
            str(claims.get("name") or claims.get("preferred_username") or email.split("@")[0])
        )[:150]
        random_hash = await hash_password_async(secrets.token_urlsafe(32))
        user = User(
            name=display_name,
            email=email,
            hashed_password=random_hash,
            role=UserRole.user,
            is_active=True,
            auth_provider="oidc",
        )
        db.add(user)
        await db.flush()
    elif not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Conta desativada. Entre em contato com o administrador.",
        )

    exchange_code = secrets.token_urlsafe(32)
    await redis.setex(
        f"{OIDC_EXCHANGE_PREFIX}{exchange_code}",
        OIDC_EXCHANGE_TTL,
        json.dumps({"user_id": user.id, "login_nonce": expected_nonce}),
    )
    return exchange_code


async def exchange_oidc_code(
    db: AsyncSession,
    exchange_code: str,
    login_nonce: str | None,
) -> TokenResponse:
    """Consome exchange_code efemero atomicamente e retorna TokenResponse (respeitando MFA TOTP)."""
    redis = await get_redis()
    key = f"{OIDC_EXCHANGE_PREFIX}{exchange_code}"
    raw = await redis.getdel(key)
    if not raw:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Codigo de sessao invalido ou expirado.",
        )

    exchange_data = json.loads(raw)
    expected_nonce = str(exchange_data.get("login_nonce") or "")
    if not login_nonce or not expected_nonce or not hmac.compare_digest(login_nonce, expected_nonce):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Sessao de navegador invalida para concluir o login.",
        )

    user_id = int(exchange_data["user_id"])
    user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    if not user or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Usuario nao encontrado ou inativo.",
        )

    if user.totp_enabled:
        mfa_token = create_access_token(
            subject=str(user.id),
            expires_delta=timedelta(minutes=5),
            token_type="mfa_pending",
        )
        return TokenResponse(
            access_token="",
            refresh_token="",
            mfa_required=True,
            mfa_token=mfa_token,
        )

    return TokenResponse(
        access_token=create_access_token(subject=str(user.id)),
        refresh_token=create_refresh_token(subject=str(user.id)),
    )
