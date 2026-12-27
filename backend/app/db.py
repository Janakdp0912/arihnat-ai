"""Database engine and session factory.

The app runs on PostgreSQL. ``DATABASE_URL`` selects the server; when it points
at a local host the bundled PostgreSQL (see ``app.pg_local``) is started on
demand. SQLite is still understood by the engine builder for one-off tooling.
"""

from __future__ import annotations

import logging

from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

from .config import settings

log = logging.getLogger(__name__)

_IS_SQLITE = "sqlite" in settings.database_url
_IS_POSTGRES = settings.database_url.startswith(("postgresql", "postgres://"))

_ENGINE_OPTIONS: dict = {"pool_pre_ping": True}
if _IS_SQLITE:
    _ENGINE_OPTIONS["connect_args"] = {"check_same_thread": False}
elif _IS_POSTGRES:
    _ENGINE_OPTIONS.update(
        pool_size=10,
        max_overflow=20,
        pool_recycle=1800,
    )

engine = create_engine(settings.database_url, **_ENGINE_OPTIONS)

SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
Base = declarative_base()

# Columns added after the first release. Fresh databases get them from the
# models; this keeps an existing database from needing a migration tool.
_WANTED_COLUMNS = {
    "brokerage_sources": {"priority": "INTEGER DEFAULT 3", "website": "TEXT DEFAULT ''"},
    "generations": {
        "report_ids": "TEXT DEFAULT '[]'",
        "digest": "TEXT DEFAULT ''",
        "market_mode": "TEXT DEFAULT ''",
        "batch_no": "INTEGER DEFAULT 0",
    },
    "rankings": {
        "move_probability": "REAL DEFAULT 0",
        "upside_probability": "REAL DEFAULT 0",
        "impact": "TEXT DEFAULT ''",
        "signal": "TEXT DEFAULT ''",
    },
    "news_items": {
        "ai_checked_at": "TIMESTAMP", "ai_attempts": "INTEGER DEFAULT 0",
        "article_url": "TEXT DEFAULT ''", "article_status": "TEXT DEFAULT ''",
        "article_checked_at": "TIMESTAMP", "filing_text": "TEXT DEFAULT ''",
    },
    "brokerage_reports": {"ai_checked_at": "TIMESTAMP", "ai_attempts": "INTEGER DEFAULT 0"},
    "morning_items": {"impact": "TEXT DEFAULT ''"},
    "brokerage_summaries": {
        "status": "TEXT DEFAULT 'ok'",
        "error": "TEXT DEFAULT ''",
    },
    "research_calls": {
        "call_type": "TEXT DEFAULT 'research'",
        "prior_rating_raw": "TEXT DEFAULT ''",
        "rating_action": "TEXT DEFAULT ''",
        "action_source": "TEXT DEFAULT ''",
        "action_quote": "TEXT DEFAULT ''",
    },
    "research_reports": {
        "article_status": "TEXT DEFAULT ''",
        "text_pages": "INTEGER DEFAULT 0",
        "text_source": "TEXT DEFAULT ''",
        "discovered_via": "TEXT DEFAULT 'search'",
    },
    "tickers": {"origin": "TEXT DEFAULT 'curated'", "isin": "TEXT DEFAULT ''"},
}

_POSTGRES_TYPES = {
    "brokerage_sources": {"priority": "INTEGER DEFAULT 3", "website": "TEXT DEFAULT ''"},
    "generations": {
        "report_ids": "JSON DEFAULT '[]'::json",
        "digest": "TEXT DEFAULT ''",
        "market_mode": "TEXT DEFAULT ''",
        "batch_no": "INTEGER DEFAULT 0",
    },
    "rankings": {
        "move_probability": "DOUBLE PRECISION DEFAULT 0",
        "upside_probability": "DOUBLE PRECISION DEFAULT 0",
        "impact": "VARCHAR(10) DEFAULT ''",
        "signal": "VARCHAR(160) DEFAULT ''",
    },
    # AI labelling status: set once the model has read a story or report, so
    # it is never re-sent; attempts stop endless retries of a failing item.
    "news_items": {
        "ai_checked_at": "TIMESTAMP NULL", "ai_attempts": "INTEGER DEFAULT 0",
        "article_url": "TEXT DEFAULT ''", "article_status": "TEXT DEFAULT ''",
        "article_checked_at": "TIMESTAMP NULL", "filing_text": "TEXT DEFAULT ''",
    },
    "brokerage_reports": {"ai_checked_at": "TIMESTAMP NULL", "ai_attempts": "INTEGER DEFAULT 0"},
    "morning_items": {"impact": "VARCHAR(10) DEFAULT ''"},
    "brokerage_summaries": {
        "status": "TEXT DEFAULT 'ok'",
        "error": "TEXT DEFAULT ''",
    },
    "research_calls": {
        "call_type": "TEXT DEFAULT 'research'",
        "prior_rating_raw": "TEXT DEFAULT ''",
        "rating_action": "TEXT DEFAULT ''",
        "action_source": "TEXT DEFAULT ''",
        "action_quote": "TEXT DEFAULT ''",
    },
    "research_reports": {
        "article_status": "TEXT DEFAULT ''",
        "text_pages": "INTEGER DEFAULT 0",
        "text_source": "TEXT DEFAULT ''",
        "discovered_via": "TEXT DEFAULT 'search'",
    },
    "tickers": {"origin": "TEXT DEFAULT 'curated'", "isin": "TEXT DEFAULT ''"},
}


def _ensure_columns() -> None:
    """Add later columns to an existing database in place."""
    if _IS_SQLITE:
        _ensure_sqlite_columns()
    elif _IS_POSTGRES:
        _ensure_postgres_columns()


def _ensure_sqlite_columns() -> None:
    with engine.begin() as conn:
        tables = {row[0] for row in conn.exec_driver_sql(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )}
        for table, columns in _WANTED_COLUMNS.items():
            if table not in tables:
                continue
            existing = {row[1] for row in conn.exec_driver_sql(f"PRAGMA table_info({table})")}
            for name, definition in columns.items():
                if name not in existing:
                    conn.exec_driver_sql(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")
        if "generations" in tables:
            conn.exec_driver_sql(
                "UPDATE generations SET batch_no = ("
                "  SELECT COUNT(*) FROM generations g2 "
                "  WHERE g2.market = generations.market AND g2.id <= generations.id"
                ") WHERE batch_no = 0 OR batch_no IS NULL"
            )


def _ensure_postgres_columns() -> None:
    with engine.begin() as conn:
        # ALTER TABLE takes an exclusive lock even when the column already
        # exists, and while it waits for a long-running transaction every other
        # query on the table queues behind it (a second process starting, e.g.
        # a --reload or an overlapping deploy, froze the running app). So only
        # alter tables that really miss a column, and never wait long for it.
        conn.exec_driver_sql("SET LOCAL lock_timeout = '10s'")
        present: dict[str, set[str]] = {}
        for table, column in conn.exec_driver_sql(
            "SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = 'public'"
        ):
            present.setdefault(table, set()).add(column)
        for table, columns in _POSTGRES_TYPES.items():
            if table not in present:
                continue
            for name, definition in columns.items():
                if name in present[table]:
                    continue
                conn.exec_driver_sql(
                    f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {name} {definition}"
                )
        exists = conn.exec_driver_sql(
            "SELECT to_regclass('public.generations')"
        ).scalar()
        if exists:
            # Backfill per-market batch numbers for batches saved before the column existed.
            conn.exec_driver_sql(
                "UPDATE generations SET batch_no = ("
                "  SELECT COUNT(*) FROM generations g2 "
                "  WHERE g2.market = generations.market AND g2.id <= generations.id"
                ") WHERE batch_no = 0 OR batch_no IS NULL"
            )


def init_db() -> None:
    """Make sure the server is up, create tables, and patch later columns."""
    if _IS_POSTGRES and settings.pg_autostart:
        from .pg_local import ensure_running

        if not ensure_running(settings.database_url):
            log.error(
                "PostgreSQL is not reachable at %s. Start it with "
                "`python -m app.pg_local start`.",
                settings.database_url,
            )
    from .research import models as _research_models  # noqa: F401 - registers tables

    Base.metadata.create_all(bind=engine)
    _ensure_columns()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
