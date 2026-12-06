"""Thin bridge between the FastAPI route and the project-level ``agents`` package.

Heavy LangChain imports stay inside :func:`run_smart_news`, so importing this
module (and therefore the API at startup) stays cheap and cannot break the
existing pages if the agent packages are unavailable.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = PROJECT_ROOT / "backend"
PLACEHOLDER = "PASTE_YOUR_KEY"


class SmartNewsError(RuntimeError):
    """Raised for configuration or model problems the caller can act on."""


def _load_local_env() -> None:
    try:
        from dotenv import load_dotenv
    except Exception:  # pragma: no cover - dotenv ships with pydantic-settings
        return
    # .env.local is the user's local secret file, so it must win over a value
    # that an earlier request already cached in os.environ. Without override=True,
    # pasting a new key or model would require a backend restart every time.
    local = PROJECT_ROOT / ".env.local"
    if local.exists():
        load_dotenv(local, override=True)
    backend_env = BACKEND_ROOT / ".env"
    if backend_env.exists():
        load_dotenv(backend_env, override=False)
    if not os.getenv("GOOGLE_API_KEY") and os.getenv("GEMINI_API_KEY"):
        os.environ["GOOGLE_API_KEY"] = os.environ["GEMINI_API_KEY"]


def _api_key() -> str:
    """Any configured model key. Claude is preferred, Gemini stays supported."""
    return (
        os.getenv("ANTHROPIC_API_KEY")
        or os.getenv("GOOGLE_API_KEY")
        or os.getenv("GEMINI_API_KEY")
        or ""
    ).strip()


def run_smart_news(limit: int = 3, market: str = "ALL") -> dict:
    _load_local_env()
    key = _api_key()
    if not key or PLACEHOLDER in key:
        raise SmartNewsError(
            "No model API key is configured. Paste ANTHROPIC_API_KEY (or "
            "GOOGLE_API_KEY / GEMINI_API_KEY) into .env.local at the project "
            "root, then restart the backend and try again."
        )

    for path in (str(PROJECT_ROOT), str(BACKEND_ROOT)):
        if path not in sys.path:
            sys.path.insert(0, path)

    try:
        from agents.news_agent import run_smart_news as run_agent
    except ImportError as exc:
        raise SmartNewsError(
            "The deepagents integration is not installed. Run "
            "`backend/.venv/bin/pip install deepagents langchain-google-genai`."
        ) from exc

    try:
        return run_agent(limit=limit, market=market)
    except SmartNewsError:
        raise
    except Exception as exc:  # noqa: BLE001 - surface a readable API error
        raise SmartNewsError(f"News agent failed: {str(exc)[:280]}") from exc
