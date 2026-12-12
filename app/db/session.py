from collections.abc import Generator
from functools import lru_cache
import os

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings


def normalize_database_url(url: str) -> str:
    """Normalize PostgreSQL URLs for psycopg and require TLS on Render."""
    if url.startswith("postgres://"):
        url = url.replace("postgres://", "postgresql+psycopg://", 1)
    elif url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+psycopg://", 1)
    elif not url.startswith("postgresql+psycopg://"):
        return url

    if os.getenv("RENDER", "").lower() == "true":
        parsed_url = make_url(url)
        query = dict(parsed_url.query)
        query["sslmode"] = "require"
        return parsed_url.set(query=query).render_as_string(hide_password=False)
    return url


@lru_cache
def get_engine() -> Engine:
    """Create and cache the SQLAlchemy Engine."""
    settings = get_settings()
    return create_engine(normalize_database_url(settings.database_url), pool_pre_ping=True)


@lru_cache
def get_session_factory() -> sessionmaker[Session]:
    """Return a cached SQLAlchemy sessionmaker."""
    return sessionmaker(bind=get_engine(), autocommit=False, autoflush=False, expire_on_commit=False)


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a database session."""
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()
