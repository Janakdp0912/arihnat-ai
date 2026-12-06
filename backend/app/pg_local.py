"""Local PostgreSQL server management.

The project ships with a bundled PostgreSQL 16 (via the ``pgserver`` package),
so no Homebrew formula, Docker container or system install is required. This
module starts, stops and checks that server; it is only used when ``DATABASE_URL``
points at a local host. A remote Postgres (Neon, Supabase, RDS, ...) works
untouched by setting ``DATABASE_URL`` and ``PG_AUTOSTART=false``.
"""

from __future__ import annotations

import logging
import re
import socket
import subprocess
from pathlib import Path
from urllib.parse import unquote, urlparse

log = logging.getLogger(__name__)

BACKEND_DIR = Path(__file__).resolve().parents[1]
PGDATA = BACKEND_DIR / "data" / "pgdata"
SOCKET_DIR = Path.home() / ".local" / "share" / "arihant-desk" / "pg"
SERVER_LOG = PGDATA / "server.log"
SUPERUSER = "postgres"
_TIMEOUT = 60


def _bin_dir() -> Path | None:
    try:
        import pgserver  # type: ignore
    except ImportError:  # pragma: no cover - only when the bundled server is absent
        return None
    path = Path(pgserver.__file__).resolve().parent / "pginstall" / "bin"
    return path if path.exists() else None


def is_local(url: str) -> bool:
    parsed = urlparse(url)
    return parsed.scheme.startswith("postgresql") and parsed.hostname in {
        "127.0.0.1",
        "localhost",
        "::1",
    }


def _host_port(url: str) -> tuple[str, int]:
    parsed = urlparse(url)
    return parsed.hostname or "127.0.0.1", parsed.port or 5432


def _database(url: str) -> str:
    return unquote((urlparse(url).path or "/stocknews").lstrip("/")) or "stocknews"


def _user(url: str) -> str:
    return urlparse(url).username or SUPERUSER


def _run(binary: str, *args: str) -> subprocess.CompletedProcess:
    bin_dir = _bin_dir()
    if not bin_dir:
        raise RuntimeError(
            "Bundled PostgreSQL is missing. Run `pip install pgserver` inside backend/.venv."
        )
    return subprocess.run(
        [str(bin_dir / binary), *args],
        capture_output=True,
        text=True,
        timeout=_TIMEOUT,
    )


def ready(url: str, timeout: float = 1.5) -> bool:
    host, port = _host_port(url)
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _inited() -> bool:
    return (PGDATA / "PG_VERSION").exists()


def init_cluster() -> None:
    if _inited():
        return
    PGDATA.parent.mkdir(parents=True, exist_ok=True)
    result = _run(
        "initdb",
        "-D", str(PGDATA),
        "-U", SUPERUSER,
        "--auth=trust",
        "--encoding=UTF8",
        "--locale=C",
    )
    if result.returncode != 0:
        raise RuntimeError(f"initdb failed: {result.stderr.strip()}")


def start(url: str) -> None:
    host, port = _host_port(url)
    SOCKET_DIR.mkdir(parents=True, exist_ok=True)
    init_cluster()
    result = _run(
        "pg_ctl",
        "-D", str(PGDATA),
        "-l", str(SERVER_LOG),
        "-o", f"-h {host} -p {port} -k {SOCKET_DIR}",
        "-w",
        "start",
    )
    if result.returncode != 0 and not ready(url):
        raise RuntimeError(
            f"PostgreSQL did not start: {result.stderr.strip()} (see {SERVER_LOG})"
        )
    _ensure_database(url)


def stop() -> None:
    if not _inited():
        return
    _run("pg_ctl", "-D", str(PGDATA), "-m", "fast", "-w", "stop")


def status(url: str | None = None) -> bool:
    if url is None:
        from .config import settings

        url = settings.database_url
    return ready(url)


def _ensure_database(url: str) -> None:
    """Create the target database on first run."""
    host, port = _host_port(url)
    name = _database(url)
    if not re.fullmatch(r"[A-Za-z0-9_]+", name):
        raise RuntimeError(f"Unsupported database name: {name!r}")
    if name == "postgres":
        return
    check = _run(
        "psql", "-h", host, "-p", str(port), "-U", SUPERUSER, "-d", "postgres",
        "-Atc", f"SELECT 1 FROM pg_database WHERE datname = '{name}'",
    )
    if check.returncode != 0:
        raise RuntimeError(f"Could not inspect databases: {check.stderr.strip()}")
    if check.stdout.strip() == "1":
        return
    created = _run(
        "createdb", "-h", host, "-p", str(port), "-U", SUPERUSER, "-O", _user(url), name,
    )
    if created.returncode != 0:
        raise RuntimeError(f"createdb failed: {created.stderr.strip()}")


def ensure_running(url: str) -> bool:
    """Start the bundled server when the URL is local and nothing answers."""
    if not is_local(url):
        return ready(url)
    try:
        if ready(url):
            # Server is up (maybe from a previous run); make sure the database exists.
            _ensure_database(url)
        else:
            start(url)
        return True
    except Exception as exc:  # noqa: BLE001 - surface as a clear startup error
        log.error("Local PostgreSQL is unavailable: %s", exc)
        return False


def cli(argv: list[str] | None = None) -> int:
    """Small command line: ``python -m app.pg_local {start|stop|status}``."""
    import sys

    from .config import settings

    args = argv if argv is not None else sys.argv[1:]
    command = args[0] if args else "start"
    url = settings.database_url
    if command == "start":
        ensure_running(url)
        print(f"PostgreSQL {('running' if status(url) else 'DOWN')} at "
              f"{_host_port(url)[0]}:{_host_port(url)[1]} database {_database(url)}")
        return 0 if status(url) else 1
    if command == "stop":
        stop()
        print("PostgreSQL stopped.")
        return 0
    if command == "status":
        print("running" if status(url) else "stopped")
        return 0 if status(url) else 1
    print(f"Unknown command: {command}")
    return 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(cli())
