"""Database configuration and SQLAlchemy session management."""

import logging
import os
from urllib.parse import parse_qs, urlparse

from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

logger = logging.getLogger("markethub.db")

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
env_path = os.path.join(BASE_DIR, ".env")
load_dotenv(dotenv_path=env_path)
load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL")
if not DATABASE_URL:
    raise RuntimeError(
        "DATABASE_URL is missing. Please set DATABASE_URL in backend/.env "
        "(e.g., postgresql+psycopg://postgres:password@localhost:5432/markethub)"
    )

_LOCAL_DB_HOSTS = {"postgres", "localhost", "127.0.0.1", "::1"}


def validate_database_url(
    url: str,
    *,
    environment: str | None = None,
    require_non_superuser: bool | None = None,
) -> None:
    """Enforce sslmode=require on external production PostgreSQL URLs and warn/guard against superuser."""
    parsed = urlparse(url)
    if not parsed.scheme.startswith("postgres"):
        return

    env = (environment if environment is not None else os.getenv("ENVIRONMENT", "development")).strip().lower()
    if env != "production":
        return

    host = (parsed.hostname or "").strip().lower()
    if host and host not in _LOCAL_DB_HOSTS:
        qs = parse_qs(parsed.query)
        sslmode = (qs.get("sslmode", [""])[0] or "").strip().lower()
        if sslmode not in ("require", "verify-ca", "verify-full"):
            raise RuntimeError(
                "Production external PostgreSQL DATABASE_URL must enforce sslmode=require "
                "(or verify-ca / verify-full)."
            )

    username = (parsed.username or "").strip().lower()
    if username == "postgres":
        logger.warning(
            "Production DATABASE_URL connects as superuser 'postgres'; "
            "configure a least-privilege application role (see infrastructure/scripts/create_app_db_role.sql)."
        )
        enforce_non_su = (
            require_non_superuser
            if require_non_superuser is not None
            else os.getenv("REQUIRE_NON_SUPERUSER_DB", "false").strip().lower() in ("true", "1", "yes")
        )
        if enforce_non_su:
            raise RuntimeError(
                "Production DATABASE_URL must not connect as superuser 'postgres' when REQUIRE_NON_SUPERUSER_DB=true."
            )


if not os.getenv("TESTING"):
    validate_database_url(DATABASE_URL)

engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=True,
    pool_recycle=1800,
)

SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine,
)

Base = declarative_base()


def get_db():
    """FastAPI dependency yielding an isolated database session per request."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

