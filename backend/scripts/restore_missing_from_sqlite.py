"""Restore rows that exist in the SQLite backup but are missing in PostgreSQL.

A recovery tool, not part of normal operation. It inserts only missing ids, so
current data is never overwritten, and it re-advances the id sequences.

    PYTHONPATH=. .venv/bin/python scripts/restore_missing_from_sqlite.py

Use it after an accidental delete when ``backend/data/stocknews.db`` still holds
the pre-migration copy.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import Engine

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import settings  # noqa: E402
from app.db import Base, init_db  # noqa: E402
import app.models  # noqa: E402,F401 - register every table on Base.metadata
from app.pg_local import ensure_running  # noqa: E402

BATCH = 500


def clean(value):
    """PostgreSQL text cannot contain NUL bytes; SQLite allowed them."""
    if isinstance(value, str):
        return value.replace("\x00", "")
    if isinstance(value, list):
        return [clean(item) for item in value]
    if isinstance(value, dict):
        return {key: clean(item) for key, item in value.items()}
    return value


def restore_table(src: Engine, dst: Engine, table, *, extra_filter=None) -> int:
    with src.connect() as source:
        rows = [dict(row) for row in source.execute(select(table)).mappings().all()]

    with dst.connect() as conn:
        existing = {int(value) for value in conn.execute(select(table.c.id)).scalars().all()}

    missing = [row for row in rows if int(row["id"]) not in existing]
    if extra_filter is not None:
        with dst.connect() as conn:
            missing = [row for row in missing if extra_filter(conn, row)]
    if not missing:
        return 0

    total = 0
    with dst.begin() as target:
        for start in range(0, len(missing), BATCH):
            chunk = [
                {key: clean(value) for key, value in row.items()}
                for row in missing[start:start + BATCH]
            ]
            target.execute(table.insert(), chunk)
            total += len(chunk)
    return total


def reset_sequences(engine: Engine, table_names: list[str]) -> None:
    with engine.begin() as conn:
        for name in table_names:
            conn.execute(
                text(
                    f"SELECT setval(pg_get_serial_sequence('\"{name}\"', 'id'), "
                    f"COALESCE((SELECT MAX(id) FROM \"{name}\"), 1), "
                    f"(SELECT COUNT(*) FROM \"{name}\") > 0)"
                )
            )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--sqlite",
        default=str(Path(__file__).resolve().parents[1] / "data" / "stocknews.db"),
        help="Path to the SQLite backup.",
    )
    args = parser.parse_args()

    path = Path(args.sqlite).resolve()
    if not path.exists():
        raise SystemExit(f"SQLite backup not found: {path}")
    if not settings.database_url.startswith(("postgresql", "postgres://")):
        raise SystemExit("DATABASE_URL must point at PostgreSQL.")
    if not ensure_running(settings.database_url):
        raise SystemExit("PostgreSQL is not reachable.")

    src = create_engine(f"sqlite:///{path}")
    dst = create_engine(settings.database_url, pool_pre_ping=True)
    init_db()

    tables = {table.name: table for table in Base.metadata.sorted_tables}

    def news_exists(conn, row) -> bool:
        news_id = row.get("news_item_id")
        if news_id is None:
            return True
        return conn.execute(
            text("SELECT 1 FROM news_items WHERE id = :id"), {"id": news_id}
        ).scalar() is not None

    def not_already_linked(conn, row) -> bool:
        if not news_exists(conn, row):
            return False
        table_name = "news_views" if "view_count" in row else "news_agent_summaries"
        return conn.execute(
            text(
                f"SELECT 1 FROM {table_name} WHERE news_item_id = :id"
            ),
            {"id": row.get("news_item_id")},
        ).scalar() is None

    plan = [
        ("news_items", None),
        ("news_signals", news_exists),
        ("news_views", not_already_linked),
        ("news_agent_summaries", not_already_linked),
    ]

    print(f"Restoring {path.name} -> {settings.database_url}\n")
    print(f"{'table':26} {'restored':>9}")
    print("-" * 37)
    for name, extra in plan:
        table = tables.get(name)
        if table is None:
            print(f"{name:26} {'skipped':>9}")
            continue
        restored = restore_table(src, dst, table, extra_filter=extra)
        print(f"{name:26} {restored:>9}")

    reset_sequences(dst, [name for name, _ in plan if name in tables])
    print("-" * 37)
    print("Sequences advanced. Done.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
