"""Copy the existing SQLite database into PostgreSQL.

Run from ``backend/``:

    PYTHONPATH=. .venv/bin/python scripts/migrate_sqlite_to_postgres.py

Ids are preserved, so saved sessions, batches and links keep working. The
destination schema is created from the models first. Re-running without
``--truncate`` stops if the destination already has rows.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from sqlalchemy import create_engine, func, select, text
from sqlalchemy.engine import Engine

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import settings  # noqa: E402
from app.db import Base, init_db  # noqa: E402
import app.models  # noqa: E402,F401 - register every table on Base.metadata
from app.pg_local import ensure_running  # noqa: E402

BATCH = 500


def source_engine(path: Path) -> Engine:
    if not path.exists():
        raise SystemExit(f"SQLite database not found: {path}")
    return create_engine(f"sqlite:///{path}")


def dest_engine() -> Engine:
    url = settings.database_url
    if not url.startswith(("postgresql", "postgres://")):
        raise SystemExit(
            "DATABASE_URL must point at PostgreSQL. Set it in backend/.env first."
        )
    if not ensure_running(url):
        raise SystemExit("PostgreSQL is not reachable. Run `python -m app.pg_local start`.")
    return create_engine(url, pool_pre_ping=True)


def source_table_names(engine: Engine) -> set[str]:
    with engine.connect() as conn:
        return set(conn.dialect.get_table_names(conn))


def truncate(engine: Engine) -> None:
    names = ", ".join(f'"{table.name}"' for table in Base.metadata.sorted_tables)
    with engine.begin() as conn:
        conn.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))


def clean(value):
    """PostgreSQL text cannot contain NUL bytes; SQLite allowed them."""
    if isinstance(value, str):
        return value.replace("\x00", "")
    if isinstance(value, list):
        return [clean(item) for item in value]
    if isinstance(value, dict):
        return {key: clean(item) for key, item in value.items()}
    return value


def copy_table(src: Engine, dst: Engine, table) -> int:
    total = 0
    with src.connect() as source, dst.begin() as target:
        rows = source.execute(select(table)).mappings().all()
        for start in range(0, len(rows), BATCH):
            chunk = [{key: clean(value) for key, value in dict(row).items()}
                     for row in rows[start:start + BATCH]]
            if chunk:
                target.execute(table.insert(), chunk)
                total += len(chunk)
    return total


def reset_sequences(engine: Engine) -> None:
    with engine.begin() as conn:
        for table in Base.metadata.sorted_tables:
            if "id" not in table.columns:
                continue
            conn.execute(
                text(
                    f"SELECT setval(pg_get_serial_sequence('\"{table.name}\"', 'id'), "
                    f"COALESCE((SELECT MAX(id) FROM \"{table.name}\"), 1), "
                    f"(SELECT COUNT(*) FROM \"{table.name}\") > 0)"
                )
            )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--sqlite",
        default=str(Path(__file__).resolve().parents[1] / "data" / "stocknews.db"),
        help="Path to the existing SQLite file.",
    )
    parser.add_argument(
        "--truncate",
        action="store_true",
        help="Clear the destination tables before copying.",
    )
    args = parser.parse_args()

    src = source_engine(Path(args.sqlite).resolve())
    dst = dest_engine()

    init_db()  # creates/updates the schema on the destination

    available = source_table_names(src)
    tables = [t for t in Base.metadata.sorted_tables if t.name in available]

    if not args.truncate:
        with dst.connect() as conn:
            for table in tables:
                count = conn.execute(select(func.count()).select_from(table)).scalar() or 0
                if count:
                    raise SystemExit(
                        f"Destination table {table.name} already has {count} rows. "
                        "Re-run with --truncate to replace it."
                    )

    if args.truncate:
        truncate(dst)

    print(f"Migrating {args.sqlite} -> {settings.database_url}\n")
    print(f"{'table':28} {'rows':>8}")
    print("-" * 38)
    total = 0
    for table in tables:
        copied = copy_table(src, dst, table)
        total += copied
        print(f"{table.name:28} {copied:>8}")
    reset_sequences(dst)
    print("-" * 38)
    print(f"{'total':28} {total:>8}\n")
    print("Sequences advanced. Done.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
