"""Pytest fixtures for SakhiFlow unit, property, ledger, and API tests."""

import os
from collections.abc import Generator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.db.session import build_engine

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _can_connect(url: str) -> bool:
    if not url.startswith("postgresql"):
        return False
    try:
        eng = build_engine(url)
        with eng.connect() as conn:
            conn.execute(text("SELECT 1"))
        eng.dispose()
        return True
    except Exception:
        return False


def _run_alembic_upgrade(database_url: str) -> None:
    alembic_cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(BACKEND_DIR / "app" / "db" / "migrations"))
    alembic_cfg.set_main_option("sqlalchemy.url", database_url)
    command.upgrade(alembic_cfg, "head")


@pytest.fixture()
def db_engine(tmp_path: Path) -> Generator[Engine, None, None]:
    """Provide a migrated database engine (PostgreSQL if available, else SQLite)."""
    pg_url = os.getenv("TEST_DATABASE_URL") or os.getenv("DATABASE_URL", "")
    if _can_connect(pg_url):
        _run_alembic_upgrade(pg_url)
        eng = build_engine(pg_url)
        # Clean non-ledger tables or use isolated test DB in CI; reset schema cleanly per test
        with eng.begin() as conn:
            conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
        _run_alembic_upgrade(pg_url)
        yield eng
        eng.dispose()
        return

    db_file = tmp_path / "test_sakhiflow.db"
    sqlite_url = f"sqlite:///{db_file.as_posix()}"
    _run_alembic_upgrade(sqlite_url)
    eng = build_engine(sqlite_url)
    yield eng
    eng.dispose()


@pytest.fixture()
def db_session(db_engine: Engine) -> Generator[Session, None, None]:
    """Provide a SQLAlchemy Session bound to the migrated test database."""
    factory = sessionmaker(
        bind=db_engine, autoflush=False, autocommit=False, expire_on_commit=False
    )
    session = factory()
    try:
        yield session
    finally:
        session.close()
