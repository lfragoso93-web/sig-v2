import logging
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.database import get_db
from app.core.auth import get_current_user
from app.core.limiter import get_client_ip, limiter
from app.core.security import (
    hash_password_async,
    monotonic_timestamp,
    verify_password_async,
)
from app.core.token_blacklist import revoke_user_sessions
from app.models.user import User
from app.schemas.user import (
    CURRENT_RESPONSIBILITY_VERSION,
    CURRENT_TERMS_VERSION,
    LegalAcceptanceRequest,
    TourStatusUpdate,
    UserPasswordUpdate,
    UserResponse,
    UserUpdate,
)
from app.schemas.auth import MessageResponse
from app.services.audit_log_service import AuditLogService
from app.services.email_service import (
    send_account_deleted_email,
    send_password_changed_email,
)
from app.services.user_service import update_user, delete_user

logger = logging.getLogger(__name__)

router = APIRouter(tags=["users"])


@router.get("/me", response_model=UserResponse)
async def get_me(current_user: User = Depends(get_current_user)):
    return current_user


@router.patch("/me", response_model=UserResponse)
async def update_me(
    data: UserUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await update_user(db, current_user.id, data)


@router.patch("/me/password", response_model=MessageResponse)
@limiter.limit("5/minute")
async def change_my_password(
    request: Request,
    data: UserPasswordUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if not await verify_password_async(data.current_password, current_user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Senha atual invalida",
        )

    current_user.hashed_password = await hash_password_async(data.new_password)
    try:
        ip_address = get_client_ip(request)
    except Exception:
        ip_address = request.client.host if request.client else None
    user_agent = request.headers.get("User-Agent")

    try:
        await AuditLogService.log_action(
            db=db,
            user_id=current_user.id,
            action="UPDATE",
            resource_type="UserPassword",
            resource_id=current_user.id,
            new_values={"origin": "alteracao_configuracoes_conta"},
            ip_address=ip_address,
            user_agent=user_agent[:500] if user_agent else None,
            status="SUCCESS",
        )
    except Exception as exc:
        logger.warning("Falha ao registrar audit_log de senha alterada: %s", exc)

    user_id = current_user.id
    user_email = current_user.email
    user_name = current_user.name or current_user.email

    # Persiste nova senha e cutoff duravel atomicamente na mesma transacao.
    current_user.tokens_valid_after = monotonic_timestamp()
    await db.commit()

    # Apos o commit (nova senha ja visivel), marca revogacao em Redis e avanca
    # o cutoff duravel para fechar a janela de logins concorrentes pre-commit.
    revoked_ts = await revoke_user_sessions(user_id)
    try:
        await db.execute(
            update(User)
            .where(User.id == user_id)
            .values(tokens_valid_after=revoked_ts)
        )
        await db.commit()
    except Exception as exc:
        await db.rollback()
        logger.warning(
            "Falha ao avancar cutoff pos-commit de sessoes (user_id=%s): %s",
            user_id,
            exc,
        )
    try:
        await send_password_changed_email(
            user_email,
            user_name,
            origin="alteração nas configurações da conta",
        )
    except Exception as exc:
        logger.warning("Falha ao enviar aviso de senha alterada: %s", exc)
    return MessageResponse(message="Senha alterada com sucesso")


@router.patch("/me/onboarding", response_model=UserResponse)
async def complete_onboarding(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Marca o onboarding do usuario autenticado como concluido."""
    return await update_user(db, current_user.id, UserUpdate(onboarding_completed=True))


@router.post("/me/legal-acceptance", response_model=UserResponse)
async def accept_legal_terms(
    request: Request,
    data: LegalAcceptanceRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Registra o aceite obrigatorio do Termo de Uso e do Termo de Responsabilidades."""
    if not data.accepted_terms or not data.accepted_responsibility:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "E obrigatorio aceitar tanto o Termo de Uso quanto o Termo de "
                "Responsabilidades para utilizar o sistema."
            ),
        )

    now_utc = datetime.now(timezone.utc)
    terms_ver = (data.terms_version or CURRENT_TERMS_VERSION).strip()[:32]
    resp_ver = (data.responsibility_version or CURRENT_RESPONSIBILITY_VERSION).strip()[:32]

    current_user.terms_accepted_at = now_utc
    current_user.terms_version = terms_ver
    current_user.responsibility_accepted_at = now_utc
    current_user.responsibility_version = resp_ver

    try:
        ip_address = get_client_ip(request)
    except Exception:
        ip_address = request.client.host if request.client else None
    user_agent = request.headers.get("User-Agent")

    try:
        await AuditLogService.log_action(
            db=db,
            user_id=current_user.id,
            action="ACCEPT_LEGAL_TERMS",
            resource_type="UserLegalAcceptance",
            resource_id=current_user.id,
            new_values={
                "terms_version": terms_ver,
                "responsibility_version": resp_ver,
                "accepted_at": now_utc.isoformat(),
            },
            ip_address=ip_address,
            user_agent=user_agent[:500] if user_agent else None,
            status="SUCCESS",
        )
    except Exception as exc:
        logger.warning("Falha ao registrar audit_log de aceite legal: %s", exc)

    await db.commit()
    await db.refresh(current_user)
    return current_user


@router.patch("/me/tour", response_model=UserResponse)
async def update_tour_status(
    data: TourStatusUpdate | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Atualiza o status de conclusao do tour guiado de primeiro acesso."""
    completed = data.completed if data is not None else True
    return await update_user(db, current_user.id, UserUpdate(tour_completed=completed))


@router.delete("/me", response_model=MessageResponse, status_code=status.HTTP_200_OK)
async def delete_me(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    O usuario exclui a propria conta permanentemente.
    Remove todos os dados associados via ON DELETE CASCADE no PostgreSQL.
    """
    email = current_user.email
    name = current_user.name or current_user.email
    await delete_user(db, current_user.id)
    try:
        await send_account_deleted_email(email, name)
    except Exception as exc:
        logger.warning("Falha ao enviar e-mail de exclusão de conta: %s", exc)
    return MessageResponse(message="Conta excluida com sucesso")
