"""Rotas de autenticacao, seguranca, OAuth e MFA do SGI v2."""

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.limiter import get_client_ip, limiter
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
)
from app.core.token_blacklist import (
    blacklist_token,
    is_blacklisted,
    is_token_revoked_by_cutoff,
    is_user_session_revoked,
)
from app.models.user import User
from app.schemas.auth import (
    ForgotPasswordRequest,
    ForgotPasswordResponse,
    GoogleCallbackRequest,
    GoogleOAuthUrlResponse,
    LoginRequest,
    MessageResponse,
    MfaDisableRequest,
    MfaEnableRequest,
    MfaSetupResponse,
    MfaStatusResponse,
    MfaVerifyRequest,
    RefreshRequest,
    ResetPasswordRequest,
    TokenResponse,
)
from app.schemas.user import UserCreate
from app.services import auth_service, oidc_service
from app.services.user_service import get_user_by_id

router = APIRouter(tags=["auth"])


def _extract_request_metadata(
    request: Request,
) -> tuple[str | None, str | None]:
    """Extrai IP real e User-Agent da requisicao para trilha de auditoria."""
    try:
        ip_address = get_client_ip(request)
    except Exception:
        ip_address = request.client.host if request.client else None
    user_agent = request.headers.get("User-Agent")
    if user_agent:
        user_agent = user_agent[:500]
    return ip_address, user_agent


@router.post("/login", response_model=TokenResponse)
@limiter.limit(settings.LOGIN_RATE_LIMIT)
async def login(
    request: Request,
    data: LoginRequest,
    db: AsyncSession = Depends(get_db),
):
    """Autenticacao por e-mail e senha com lockout e suporte a MFA."""
    return await auth_service.login(db, data)


@router.post(
    "/register",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
)
@limiter.limit(settings.REGISTER_RATE_LIMIT)
async def register(
    request: Request,
    data: UserCreate,
    db: AsyncSession = Depends(get_db),
):
    """Cadastro publico com envio de e-mail de boas-vindas."""
    return await auth_service.register_user(db, data)


@router.post("/forgot-password", response_model=ForgotPasswordResponse)
@limiter.limit("20/hour")
async def request_password_reset(
    request: Request,
    data: ForgotPasswordRequest,
    db: AsyncSession = Depends(get_db),
):
    """Inicia recuperacao de senha apenas para usuarios existentes e envia link por e-mail."""
    ip_address, user_agent = _extract_request_metadata(request)
    await auth_service.forgot_password(
        db,
        data.email,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    await db.commit()
    return ForgotPasswordResponse(
        message=(
            "Instrucoes de recuperacao foram enviadas para o seu e-mail."
        ),
        reset_token=None,
    )


@router.post("/reset-password", response_model=MessageResponse)
@limiter.limit(settings.RESET_PASSWORD_RATE_LIMIT)
async def confirm_password_reset(
    request: Request,
    data: ResetPasswordRequest,
    db: AsyncSession = Depends(get_db),
):
    """Redefine a senha usando token de recuperacao valido e de uso unico."""
    ip_address, user_agent = _extract_request_metadata(request)
    await auth_service.reset_password(
        db,
        data.token,
        data.new_password,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    await db.commit()
    return MessageResponse(message="Senha redefinida com sucesso")


@router.post("/refresh", response_model=TokenResponse)
@limiter.limit("20/minute")
async def refresh(
    request: Request,
    data: RefreshRequest,
    db: AsyncSession = Depends(get_db),
):
    """Troca um refresh token valido por um novo par access + refresh."""
    payload = decode_token(data.refresh_token)

    if not payload or payload.get("type") != "refresh":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token invalido ou expirado.",
        )

    jti = payload.get("jti")
    if not jti:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token sem jti — faca login novamente.",
        )

    if await is_blacklisted(jti):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token ja utilizado ou revogado.",
        )

    user_id = int(payload["sub"])
    if await is_user_session_revoked(user_id, payload):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Sessao revogada por alteracao de senha. Faca login novamente.",
        )

    await blacklist_token(jti, payload["exp"])

    user = await get_user_by_id(db, user_id)
    if not user or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Usuario nao encontrado ou inativo.",
        )
    if is_token_revoked_by_cutoff(payload, getattr(user, "tokens_valid_after", None)):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Sessao revogada por alteracao de senha. Faca login novamente.",
        )

    new_access = create_access_token(subject=payload["sub"])
    new_refresh = create_refresh_token(subject=payload["sub"])
    return TokenResponse(
        access_token=new_access,
        refresh_token=new_refresh,
        token_type="bearer",
        mfa_required=False,
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit("30/minute")
async def logout(request: Request, data: RefreshRequest):
    """Revoga o refresh token enviado."""
    payload = decode_token(data.refresh_token)
    if payload and payload.get("type") == "refresh":
        jti = payload.get("jti")
        if jti:
            await blacklist_token(jti, payload["exp"])


# ── Google OAuth 2.0 (Issue #97) ──────────────────────────────────────────


@router.get("/google/url", response_model=GoogleOAuthUrlResponse)
async def get_google_oauth_url(check_only: bool = False):
    """Retorna URL de autorizacao Google com protecao anti-CSRF (ou apenas status quando check_only=true)."""
    url, enabled = await auth_service.get_google_login_url(check_only=check_only)
    return GoogleOAuthUrlResponse(url=url, enabled=enabled)


@router.post("/google/callback", response_model=TokenResponse)
@limiter.limit(settings.LOGIN_RATE_LIMIT)
async def google_callback(
    request: Request,
    data: GoogleCallbackRequest,
    db: AsyncSession = Depends(get_db),
):
    """Troca authorization code por sessao autenticada no SGI v2."""
    tokens = await auth_service.handle_google_callback(
        db, data.code, data.state
    )
    await db.commit()
    return tokens


# ── Autenticacao Multi-Fator (MFA TOTP) ───────────────────────────────────


@router.post("/mfa/setup", response_model=MfaSetupResponse)
async def mfa_setup(
    current_user: User = Depends(get_current_user),
):
    """Gera segredo TOTP e codigos descartaveis para habilitacao do MFA."""
    return await auth_service.setup_mfa(current_user)


@router.post("/mfa/enable", response_model=MessageResponse)
@limiter.limit("10/minute")
async def mfa_enable(
    request: Request,
    data: MfaEnableRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Ativa o segundo fator de autenticacao com validacao de codigo."""
    await auth_service.enable_mfa(db, current_user, data)
    await db.commit()
    return MessageResponse(
        message="Autenticacao de dois fatores ativada com sucesso."
    )


@router.post("/mfa/disable", response_model=MessageResponse)
@limiter.limit("10/minute")
async def mfa_disable(
    request: Request,
    data: MfaDisableRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Desativa o MFA com confirmacao de codigo de seguranca."""
    await auth_service.disable_mfa(db, current_user, data.code)
    await db.commit()
    return MessageResponse(
        message="Autenticacao de dois fatores desativada com sucesso."
    )


@router.get("/mfa/status", response_model=MfaStatusResponse)
async def mfa_status(
    current_user: User = Depends(get_current_user),
):
    """Informa se o usuario possui MFA ativado e o provedor de autenticacao."""
    return auth_service.get_mfa_status(current_user)


@router.post("/mfa/verify", response_model=TokenResponse)
@limiter.limit(settings.LOGIN_RATE_LIMIT)
async def mfa_verify(
    request: Request,
    data: MfaVerifyRequest,
    db: AsyncSession = Depends(get_db),
):
    """Conclui o login verificando o codigo TOTP ou codigo de backup."""
    tokens = await auth_service.verify_mfa_login(
        db, data.mfa_token, data.code
    )
    await db.commit()
    return tokens


# ── Ecossistema OIDC (Authentik SSO) ──────────────────────────────────────


class OidcExchangeRequest(BaseModel):
    code: str


@router.get("/oidc/login")
async def oidc_login():
    """Redireciona para o login unificado do ecossistema (OIDC + PKCE + nonce de navegador)."""
    url, login_nonce = await oidc_service.build_oidc_login_url()
    is_secure = settings.ENVIRONMENT.strip().lower() != "development"
    response = RedirectResponse(url=url, status_code=status.HTTP_302_FOUND)
    response.set_cookie(
        key=oidc_service.OIDC_NONCE_COOKIE,
        value=login_nonce,
        max_age=oidc_service.OIDC_STATE_TTL,
        httponly=True,
        secure=is_secure,
        samesite="lax",
        path="/api/v1/auth/oidc",
    )
    return response


@router.get("/oidc/callback")
async def oidc_callback(
    request: Request,
    code: str,
    state: str,
    db: AsyncSession = Depends(get_db),
):
    """Recebe callback OIDC, vincula e-mail verificado e emite codigo efemero."""
    login_nonce = request.cookies.get(oidc_service.OIDC_NONCE_COOKIE)
    exchange_code = await oidc_service.handle_oidc_callback(db, code, state, login_nonce)
    await db.commit()
    return RedirectResponse(
        url=f"/auth/oidc/callback?code={exchange_code}",
        status_code=status.HTTP_302_FOUND,
    )


@router.post("/oidc/exchange", response_model=TokenResponse)
@limiter.limit("20/minute")
async def oidc_exchange(
    request: Request,
    response: Response,
    data: OidcExchangeRequest,
    db: AsyncSession = Depends(get_db),
):
    """Troca codigo efemero OIDC por access/refresh token (ou desafio MFA interno)."""
    login_nonce = request.cookies.get(oidc_service.OIDC_NONCE_COOKIE)
    tokens = await oidc_service.exchange_oidc_code(db, data.code, login_nonce)
    is_secure = settings.ENVIRONMENT.strip().lower() != "development"
    response.delete_cookie(
        key=oidc_service.OIDC_NONCE_COOKIE,
        path="/api/v1/auth/oidc",
        httponly=True,
        secure=is_secure,
        samesite="lax",
    )
    return tokens
