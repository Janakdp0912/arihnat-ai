"""Bridge between the API and the project-level brokerage deep agent.

Heavy LangChain imports happen inside the functions so the API starts fast and
the existing pages keep working even if the agent packages are unavailable.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = PROJECT_ROOT / "backend"
PLACEHOLDER = "PASTE_YOUR_KEY"


class BrokerageAgentError(RuntimeError):
    """Configuration or model problem the caller can act on."""


def _load_local_env() -> None:
    try:
        from dotenv import load_dotenv
    except Exception:  # pragma: no cover
        return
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


def _agent_module():
    for path in (str(PROJECT_ROOT), str(BACKEND_ROOT)):
        if path not in sys.path:
            sys.path.insert(0, path)
    try:
        from agents import brokerage_agent
    except ImportError as exc:
        raise BrokerageAgentError(
            "The deepagents integration is not installed. Run "
            "`backend/.venv/bin/pip install deepagents langchain-google-genai`."
        ) from exc
    return brokerage_agent


def get_cached_summary(report_id: int) -> dict:
    _load_local_env()
    module = _agent_module()
    cached = module.cached_summary(report_id)
    return cached or {"available": False, "report_id": int(report_id)}


def run_report(report_id: int, force: bool = False) -> dict:
    _load_local_env()
    if not _api_key() or PLACEHOLDER in _api_key():
        raise BrokerageAgentError(
            "No model API key is configured. Paste ANTHROPIC_API_KEY (or "
            "GOOGLE_API_KEY / GEMINI_API_KEY) into .env.local, then retry."
        )
    module = _agent_module()
    try:
        return module.run_report_agent(report_id, force=force)
    except BrokerageAgentError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise BrokerageAgentError(str(exc)[:400]) from exc


def _candidate_ids(limit: int, market: str, force: bool) -> list[int]:
    from sqlalchemy import func, select

    from .db import SessionLocal
    from .models import BrokerageReport, BrokerageSource, BrokerageSummary

    db = SessionLocal()
    try:
        effective = func.coalesce(BrokerageReport.published_at, BrokerageReport.fetched_at)
        stmt = select(BrokerageReport.id).join(
            BrokerageSource, BrokerageReport.source_id == BrokerageSource.id
        )
        if market.upper() != "ALL":
            stmt = stmt.where(BrokerageSource.market == market.upper())
        if not force:
            stmt = stmt.outerjoin(
                BrokerageSummary, BrokerageSummary.report_id == BrokerageReport.id
            ).where(BrokerageSummary.id.is_(None))
        stmt = stmt.order_by(effective.desc()).limit(limit)
        return [int(value) for value in db.execute(stmt).scalars().all()]
    finally:
        db.close()


def run_latest(limit: int = 5, market: str = "ALL", force: bool = False) -> dict:
    """Run the brokerage agent over the newest reports that lack a summary."""
    _load_local_env()
    if not _api_key() or PLACEHOLDER in _api_key():
        raise BrokerageAgentError(
            "No model API key is configured. Paste ANTHROPIC_API_KEY (or "
            "GOOGLE_API_KEY / GEMINI_API_KEY) into .env.local, then retry."
        )
    candidate_ids = _candidate_ids(limit, market, force)
    module = _agent_module()
    results: list[dict] = []
    failures: list[dict] = []
    for report_id in candidate_ids:
        try:
            results.append(module.run_report_agent(report_id, force=force))
        except Exception as exc:  # noqa: BLE001 - keep the batch going
            failures.append({"report_id": report_id, "error": str(exc)[:240]})
    return {
        "requested": limit,
        "processed": len(candidate_ids),
        "succeeded": len(results),
        "failed": len(failures),
        "results": results,
        "failures": failures,
    }
