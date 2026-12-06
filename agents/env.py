"""Load the project's local secrets for any agent entry point.

Background jobs (scheduler) call agents directly, without going through the
API service wrappers, so they must load `.env.local` themselves.
"""

from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def load_local_env() -> None:
    try:
        from dotenv import load_dotenv
    except Exception:  # pragma: no cover - python-dotenv ships with pydantic-settings
        return
    local = PROJECT_ROOT / ".env.local"
    if local.exists():
        load_dotenv(local, override=True)
    backend_env = PROJECT_ROOT / "backend" / ".env"
    if backend_env.exists():
        load_dotenv(backend_env, override=False)
    if not os.getenv("GOOGLE_API_KEY") and os.getenv("GEMINI_API_KEY"):
        os.environ["GOOGLE_API_KEY"] = os.environ["GEMINI_API_KEY"]
