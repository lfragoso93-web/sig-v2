"""Testes unitários de aceite legal (Termo de Uso + Responsabilidades) e tour guiado no SGI."""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from app.models.user import User, UserRole
from app.routers.users import accept_legal_terms, update_tour_status
from app.schemas.user import (
    CURRENT_RESPONSIBILITY_VERSION,
    CURRENT_TERMS_VERSION,
    LegalAcceptanceRequest,
    TourStatusUpdate,
    UserResponse,
)


def _make_user(
    *,
    terms_accepted_at: datetime | None = None,
    responsibility_accepted_at: datetime | None = None,
    tour_completed: bool = False,
) -> User:
    now = datetime.now(timezone.utc)
    return User(
        id=42,
        name="Usuário Teste",
        email="teste@sgi.local",
        hashed_password="hash",
        role=UserRole.user,
        is_active=True,
        onboarding_completed=False,
        tour_completed=tour_completed,
        terms_accepted_at=terms_accepted_at,
        terms_version=CURRENT_TERMS_VERSION if terms_accepted_at else None,
        responsibility_accepted_at=responsibility_accepted_at,
        responsibility_version=(
            CURRENT_RESPONSIBILITY_VERSION if responsibility_accepted_at else None
        ),
        created_at=now,
        updated_at=now,
    )


def test_requires_legal_acceptance_property_and_schema():
    pending = _make_user()
    assert pending.requires_legal_acceptance is True
    resp = UserResponse.model_validate(pending)
    assert resp.requires_legal_acceptance is True
    assert resp.tour_completed is False

    now = datetime.now(timezone.utc)
    partial = _make_user(terms_accepted_at=now, responsibility_accepted_at=None)
    assert partial.requires_legal_acceptance is True

    complete = _make_user(
        terms_accepted_at=now,
        responsibility_accepted_at=now,
        tour_completed=True,
    )
    assert complete.requires_legal_acceptance is False
    resp_ok = UserResponse.model_validate(complete)
    assert resp_ok.requires_legal_acceptance is False
    assert resp_ok.tour_completed is True


@pytest.mark.asyncio
async def test_accept_legal_terms_rejects_partial_acceptance():
    user = _make_user()
    req = SimpleNamespace(headers={"User-Agent": "pytest"}, client=SimpleNamespace(host="127.0.0.1"))
    db = MagicMock()
    db.commit = AsyncMock()
    db.refresh = AsyncMock()

    with pytest.raises(HTTPException) as exc:
        await accept_legal_terms(
            request=req,  # type: ignore[arg-type]
            data=LegalAcceptanceRequest(accepted_terms=True, accepted_responsibility=False),
            db=db,
            current_user=user,
        )
    assert exc.value.status_code == 400
    assert user.terms_accepted_at is None
    assert user.responsibility_accepted_at is None


@pytest.mark.asyncio
async def test_accept_legal_terms_persists_timestamps_and_versions():
    user = _make_user()
    req = SimpleNamespace(headers={"User-Agent": "pytest"}, client=SimpleNamespace(host="127.0.0.1"))
    db = MagicMock()
    db.commit = AsyncMock()
    db.refresh = AsyncMock()

    with patch("app.routers.users.AuditLogService.log_action", new=AsyncMock()):
        result = await accept_legal_terms(
            request=req,  # type: ignore[arg-type]
            data=LegalAcceptanceRequest(
                accepted_terms=True,
                accepted_responsibility=True,
                terms_version="2026-12",
                responsibility_version="2026-12",
            ),
            db=db,
            current_user=user,
        )

    assert result.terms_accepted_at is not None
    assert result.responsibility_accepted_at is not None
    assert result.terms_version == "2026-12"
    assert result.responsibility_version == "2026-12"
    assert result.requires_legal_acceptance is False
    db.commit.assert_awaited_once()
    db.refresh.assert_awaited_once_with(user)


@pytest.mark.asyncio
async def test_update_tour_status_delegates_to_update_user():
    user = _make_user(tour_completed=False)
    updated = _make_user(tour_completed=True)
    db = MagicMock()

    with patch("app.routers.users.update_user", new=AsyncMock(return_value=updated)) as mock_upd:
        res = await update_tour_status(
            data=TourStatusUpdate(completed=True),
            db=db,
            current_user=user,
        )

    assert res.tour_completed is True
    mock_upd.assert_awaited_once()
