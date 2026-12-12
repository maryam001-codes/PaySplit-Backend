"""Shared test database factory.

Tests use in-memory SQLite by default. Set TEST_DATABASE_URL to a disposable
PostgreSQL database to run the same API tests against real PostgreSQL
(enums, constraints and row locks behave differently there). The database is
wiped before each test, so never point it at data you want to keep.
"""

import os

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.db.session import normalize_database_url
import app.models  # noqa: F401


def make_test_engine() -> Engine:
    url = os.getenv("TEST_DATABASE_URL", "").strip()
    if not url:
        return create_engine(
            "sqlite+pysqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
    engine = create_engine(normalize_database_url(url))
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    return engine
