from typing import TYPE_CHECKING
import enum
from sqlalchemy import Boolean, Enum as SAEnum, Float, String
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.core.database import Base
from app.models.base import TimestampMixin

if TYPE_CHECKING:
    from app.models.portfolio import Portfolio


class UserRole(str, enum.Enum):
    user = "user"
    superadmin = "superadmin"


class User(Base, TimestampMixin):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    email: Mapped[str] = mapped_column(
        String(255), unique=True, index=True, nullable=False
    )
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[UserRole] = mapped_column(
        SAEnum(UserRole), default=UserRole.user, nullable=False
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, nullable=False
    )
    avatar_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    onboarding_completed: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False, server_default="false"
    )

    # Autenticacao Federada (OAuth 2.0)
    auth_provider: Mapped[str] = mapped_column(
        String(30), default="local", server_default="local", nullable=False
    )
    google_sub: Mapped[str | None] = mapped_column(
        String(255), unique=True, index=True, nullable=True
    )

    # Autenticacao Multi-Fator (MFA / 2FA via TOTP)
    totp_secret: Mapped[str | None] = mapped_column(
        String(255), nullable=True
    )
    totp_enabled: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False, server_default="false"
    )
    totp_backup_codes: Mapped[str | None] = mapped_column(
        String(1000), nullable=True
    )

    # Revogacao duravel de sessoes em banco (epoch float, fallback ao Redis)
    tokens_valid_after: Mapped[float | None] = mapped_column(
        Float, nullable=True
    )

    # Relacionamentos ORM declarados
    # O delete real usa SQL direto (delete_user em user_service.py)
    # para garantir que o PostgreSQL execute ON DELETE CASCADE nativamente.
    portfolios: Mapped[list["Portfolio"]] = relationship(
        "Portfolio", back_populates="user", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<User id={self.id} email={self.email} role={self.role}>"
