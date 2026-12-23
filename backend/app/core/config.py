import re
from typing import Optional

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


_DEFAULT_ADMIN_PASSWORD = "Admin@" + "1234!"
_DEFAULT_SECRET_KEY = "change-me-" + "in-production"


class Settings(BaseSettings):
    # O mesmo .env e compartilhado entre aplicacao, Docker Compose e rotinas
    # operacionais. Variaveis que pertencem a outros componentes nao devem
    # impedir a inicializacao desta classe nem a coleta da suite de testes.
    model_config = SettingsConfigDict(
        env_file=".env",
        case_sensitive=True,
        extra="ignore",
    )

    DATABASE_URL: str = "postgresql+psycopg2://sgi:sgi@db:5432/sgi"
    ASYNC_DATABASE_URL: str = "postgresql+asyncpg://sgi:sgi@db:5432/sgi"
    APP_DEBUG: bool = False
    ENVIRONMENT: str = "development"
    APP_BRANCH: str = ""
    APP_COMMIT_SHA: str = ""
    REAL_DATASET_REFERENCE: str = ""
    ENABLE_SCHEDULER: bool = True
    ENABLE_BOOT_MARKET_SYNC: bool = False
    ENABLE_DAILY_BENCHMARK_SYNC: bool = True
    ADMIN_BACKUP_RETENTION_HOURS: int = 24
    B3_BOOTSTRAP_START_YEAR: Optional[int] = None
    ENABLE_B3_MARKET_CALENDAR_MONTHLY_AUDIT: bool = False
    B3_MARKET_CALENDAR_SOURCE_URL: Optional[str] = None
    B3_MARKET_CALENDAR_SOURCE_YEAR: Optional[int] = None

    SECRET_KEY: str = _DEFAULT_SECRET_KEY
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    REFRESH_TOKEN_EXPIRE_DAYS: int = 30

    QUOTES_PROVIDER_TOKEN: Optional[str] = None
    MARKET_DATA_BASE_URL: Optional[str] = None
    MARKET_DATA_RATE_LIMIT: Optional[float] = None
    MARKET_DATA_RATE_BURST: Optional[int] = None
    INTL_DATA_KEY: Optional[str] = None

    BRAPI_TOKEN: Optional[str] = None
    BRAPI_BASE_URL: str = "https://brapi.dev/api"
    BRAPI_RATE_LIMIT: float = 2.0
    BRAPI_RATE_BURST: int = 5
    ALPHA_VANTAGE_API_KEY: Optional[str] = None
    FINNHUB_API_KEY: Optional[str] = None
    TIINGO_API_KEY: Optional[str] = None

    LOGIN_RATE_LIMIT: str = "10/minute"
    REGISTER_RATE_LIMIT: str = "5/minute"
    RESET_PASSWORD_RATE_LIMIT: str = "5/minute"

    REDIS_URL: Optional[str] = "redis://redis:6379/0"
    REDIS_HOST: str = "redis"
    REDIS_PORT: int = 6379
    CORS_ORIGINS: str = "http://localhost:5173,http://localhost:3000,http://localhost:80,http://localhost"

    SUPERADMIN_EMAIL: str = "admin@sgi.com"
    SUPERADMIN_PASSWORD: str = _DEFAULT_ADMIN_PASSWORD
    SUPERADMIN_NAME: str = "Super Admin"

    # SMTP / Brevo transactional emails
    SMTP_HOST: str = "smtp-relay.brevo.com"
    SMTP_PORT: int = 587
    SMTP_USER: Optional[str] = None
    SMTP_PASSWORD: Optional[str] = None
    SMTP_USE_TLS: bool = True
    EMAILS_FROM_EMAIL: str = "noreply@sgi.lfconsultoria.dpdns.org"
    EMAILS_FROM_NAME: str = "SGI v2"
    FRONTEND_URL: str = "https://sgi.lfconsultoria.dpdns.org"

    # Google OAuth 2.0
    GOOGLE_CLIENT_ID: Optional[str] = None
    GOOGLE_CLIENT_SECRET: Optional[str] = None
    GOOGLE_REDIRECT_URI: Optional[str] = None

    # Ecossistema OIDC (Authentik SSO — opcional, preserva usuarios existentes por e-mail)
    OIDC_ISSUER_URL: Optional[str] = None
    OIDC_INTERNAL_ISSUER_URL: Optional[str] = None
    OIDC_CLIENT_ID: Optional[str] = None
    OIDC_CLIENT_SECRET: Optional[str] = None
    OIDC_REDIRECT_URI: Optional[str] = None
    CONSOLE_BRIDGE_SECRET: Optional[str] = None
    SGF_INTERNAL_URL: str = "http://sgf-backend:8000"

    # AI / LLM Support (optional providers configurable via .env or SuperAdmin panel)
    GEMINI_API_KEY: Optional[str] = None
    GEMINI_MODEL: str = "gemini-2.5-flash"
    GROQ_API_KEY: Optional[str] = None
    GROQ_MODEL: str = "llama-3.3-70b-versatile"
    OPENAI_API_KEY: Optional[str] = None
    OPENAI_MODEL: str = "gpt-4o-mini"
    OPENROUTER_API_KEY: Optional[str] = None
    OPENROUTER_MODEL: str = "openrouter/free"

    @model_validator(mode="after")
    def resolve_provider_compatibility(self) -> "Settings":
        quotes_token = self.QUOTES_PROVIDER_TOKEN or self.BRAPI_TOKEN
        intl_key = self.INTL_DATA_KEY or self.ALPHA_VANTAGE_API_KEY
        base_url = self.MARKET_DATA_BASE_URL or self.BRAPI_BASE_URL
        rate_limit = (
            self.MARKET_DATA_RATE_LIMIT
            if self.MARKET_DATA_RATE_LIMIT is not None
            else self.BRAPI_RATE_LIMIT
        )
        rate_burst = (
            self.MARKET_DATA_RATE_BURST
            if self.MARKET_DATA_RATE_BURST is not None
            else self.BRAPI_RATE_BURST
        )

        object.__setattr__(self, "QUOTES_PROVIDER_TOKEN", quotes_token)
        object.__setattr__(self, "BRAPI_TOKEN", quotes_token)
        object.__setattr__(self, "INTL_DATA_KEY", intl_key)
        object.__setattr__(self, "ALPHA_VANTAGE_API_KEY", intl_key)
        object.__setattr__(self, "MARKET_DATA_BASE_URL", base_url)
        object.__setattr__(self, "BRAPI_BASE_URL", base_url)
        object.__setattr__(self, "MARKET_DATA_RATE_LIMIT", rate_limit)
        object.__setattr__(self, "BRAPI_RATE_LIMIT", rate_limit)
        object.__setattr__(self, "MARKET_DATA_RATE_BURST", rate_burst)
        object.__setattr__(self, "BRAPI_RATE_BURST", rate_burst)
        return self

    @model_validator(mode="after")
    def validate_runtime_configuration(self) -> "Settings":
        if not self.DATABASE_URL.strip():
            raise ValueError("DATABASE_URL deve ser configurada")
        if not self.ASYNC_DATABASE_URL.startswith("postgresql+asyncpg://"):
            raise ValueError("ASYNC_DATABASE_URL deve usar postgresql+asyncpg")
        if not 1 <= self.REDIS_PORT <= 65535:
            raise ValueError("REDIS_PORT deve estar entre 1 e 65535")
        if self.ACCESS_TOKEN_EXPIRE_MINUTES <= 0:
            raise ValueError("ACCESS_TOKEN_EXPIRE_MINUTES deve ser positivo")
        if self.REFRESH_TOKEN_EXPIRE_DAYS <= 0:
            raise ValueError("REFRESH_TOKEN_EXPIRE_DAYS deve ser positivo")
        if self.ADMIN_BACKUP_RETENTION_HOURS <= 0:
            raise ValueError("ADMIN_BACKUP_RETENTION_HOURS deve ser positivo")
        if self.BRAPI_RATE_LIMIT <= 0 or self.BRAPI_RATE_BURST <= 0:
            raise ValueError("limites do provedor devem ser positivos")
        if self.ENABLE_B3_MARKET_CALENDAR_MONTHLY_AUDIT:
            source_url = self.B3_MARKET_CALENDAR_SOURCE_URL or ""
            if not re.fullmatch(r"https://www\.b3\.com\.br/.+", source_url):
                raise ValueError(
                    "fonte mensal do calendario B3 deve ser HTTPS oficial"
                )
            source_year = self.B3_MARKET_CALENDAR_SOURCE_YEAR
            if source_year is None or not 2000 <= source_year <= 2100:
                raise ValueError(
                    "ano da fonte mensal do calendario B3 deve ser valido"
                )

        if self.ENVIRONMENT.strip().lower() == "production":
            if self.APP_BRANCH != "main":
                raise ValueError("APP_BRANCH de producao deve ser main")
            if not re.fullmatch(r"[0-9a-f]{40}", self.APP_COMMIT_SHA):
                raise ValueError("APP_COMMIT_SHA de producao deve ser SHA completo")
            if not self.REAL_DATASET_REFERENCE.startswith(
                "pre-prod-backup.v3:sha256:"
            ):
                raise ValueError(
                    "REAL_DATASET_REFERENCE de producao deve ser canonica"
                )
        return self

    @field_validator("SECRET_KEY")
    @classmethod
    def validate_secret_key(cls, v: str, info) -> str:
        environment = str(info.data.get("ENVIRONMENT", "development")).strip().lower()
        if environment == "production":
            if v == _DEFAULT_SECRET_KEY:
                raise ValueError("SECRET_KEY deve ser alterada em producao")
            if len(v) < 32:
                raise ValueError("SECRET_KEY deve ter no minimo 32 caracteres em producao")
        return v

    @field_validator("SUPERADMIN_PASSWORD")
    @classmethod
    def validate_superadmin_password(cls, v: str, info) -> str:
        environment = str(info.data.get("ENVIRONMENT", "development")).strip().lower()
        if environment == "production":
            if v == _DEFAULT_ADMIN_PASSWORD:
                raise ValueError("SUPERADMIN_PASSWORD deve ser alterada em producao")
            if len(v) < 10:
                raise ValueError("SUPERADMIN_PASSWORD deve ter no minimo 10 caracteres em producao")
        return v


settings = Settings()
