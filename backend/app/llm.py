"""The one JSON-returning AI call used by the pipeline, morning list, ranking,
brokerage reading and the news assistant.

It runs on the same keys as the deep agents: Claude (``CLAUDE_MODEL_FAST``)
first, Gemini as the fallback. There is no rule-based fallback: when no model
is reachable this returns ``None`` and callers leave the item "AI pending" so
it is retried later.
"""

from __future__ import annotations

import json
import logging
import os
import re
import sys
import threading
import time
from pathlib import Path

log = logging.getLogger(__name__)

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_usage_lock = threading.Lock()
#: Running token/cost totals for this process, shown on /api/status.
#: Extra output tokens for Claude's thinking, on top of the answer budget.
THINKING_HEADROOM = 2048

_last_answer = threading.local()

USAGE = {"calls": 0, "failures": 0, "tokens_in": 0, "tokens_out": 0, "cost_usd": 0.0}


def _runtime():
    """Import the shared agent runtime (kept lazy so startup stays cheap)."""
    root = str(_PROJECT_ROOT)
    if root not in sys.path:
        sys.path.insert(0, root)
    from agents import runtime

    return runtime


def _extract_json(text: str):
    text = text.strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)\s*```", text, re.DOTALL)
    if fenced:
        text = fenced.group(1)
    start = min((i for i in (text.find("{"), text.find("[")) if i >= 0), default=-1)
    if start < 0:
        return None
    text = text[start:]
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        decoder = json.JSONDecoder()
        try:
            obj, _ = decoder.raw_decode(text)
            return obj
        except json.JSONDecodeError:
            return None


def model_chain() -> list[str]:
    """Fast Claude model first, Gemini as the fallback."""
    rt = _runtime()
    return rt.build_model_chain(
        primary=[
            os.getenv("AI_LABEL_MODEL"),
            rt.claude_model("CLAUDE_MODEL_FAST"),
            rt.claude_model("CLAUDE_MODEL"),
        ],
        fallback=[os.getenv("SMART_NEWS_FALLBACK_MODEL"), "gemini-3.5-flash"],
        default_primary="gemini-3.5-flash",
        default_fallback="gemini-3.5-flash",
    )


#: Stronger model for the few calls where reasoning quality matters most
#: (company-wide Reports analyses). Bulk labelling stays on the fast model.
DEFAULT_ANALYSIS_MODEL = "anthropic:claude-opus-5-5"


def analysis_chain() -> list[str]:
    """Strong model first (AI_ANALYSIS_MODEL overrides); the fast model as fallback."""
    rt = _runtime()
    return rt.build_model_chain(
        primary=[os.getenv("AI_ANALYSIS_MODEL"), DEFAULT_ANALYSIS_MODEL if rt.claude_available() else ""],
        fallback=[rt.claude_model("CLAUDE_MODEL_FAST"), os.getenv("SMART_NEWS_FALLBACK_MODEL"), "gemini-3.5-flash"],
        default_primary="gemini-3.5-flash",
        default_fallback="gemini-3.5-flash",
    )


def ai_available() -> bool:
    try:
        return bool(_runtime().any_model_key())
    except Exception as exc:  # noqa: BLE001 - missing packages mean no AI
        log.warning("AI runtime unavailable: %s", exc)
        return False


def ai_model_label(tier: str = "fast") -> str:
    try:
        chain = analysis_chain() if tier == "analysis" else model_chain()
        return chain[0].split(":", 1)[-1]
    except Exception:  # noqa: BLE001
        return ""


def answered_by() -> str:
    """The model that gave this thread's last successful answer (fallbacks included)."""
    return getattr(_last_answer, "model", "") or ai_model_label()


def _text_of(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and block.get("type") == "text":
                parts.append(str(block.get("text", "")))
        return "".join(parts)
    return str(content or "")


def _record(model_id: str, message, ok: bool) -> None:
    usage = getattr(message, "usage_metadata", None) or {}
    tokens_in = int(usage.get("input_tokens") or 0)
    tokens_out = int(usage.get("output_tokens") or 0)
    cost = _runtime().estimate_cost(model_id, tokens_in, tokens_out) if (tokens_in or tokens_out) else 0.0
    with _usage_lock:
        USAGE["calls"] += 1
        USAGE["failures"] += 0 if ok else 1
        USAGE["tokens_in"] += tokens_in
        USAGE["tokens_out"] += tokens_out
        USAGE["cost_usd"] = round(USAGE["cost_usd"] + cost, 6)


def complete_json(
    system: str,
    user: str,
    max_tokens: int = 1600,
    *,
    tier: str = "fast",
    images: list[bytes] | None = None,
    timeout: float = 60,
    label: str = "",
):
    """Ask the model for strict JSON. Returns the parsed object or ``None``.

    tier: "fast" (bulk work) or "analysis" (stronger model, few calls).
    images: PNG page images sent before the text (scanned-PDF transcription).
    label: name shown in the log; needed only when called through a thread pool.
    """
    if not ai_available():
        log.debug("AI skipped (not configured)")
        return None
    # Who asked, for the log (module.function). Prompts are never logged.
    frame = sys._getframe(1)
    # Calls made through a thread pool start in threading/asyncio: walk up to app code.
    for _ in range(8):
        module = frame.f_globals.get("__name__", "?")
        if (module.startswith(("app.", "agents")) and module != __name__) or frame.f_back is None:
            break
        frame = frame.f_back
    caller = label or f"{frame.f_globals.get('__name__', '?').rsplit('.', 1)[-1]}.{frame.f_code.co_name}"
    size = len(system) + len(user)
    rt = _runtime()
    try:
        chain = analysis_chain() if tier == "analysis" else model_chain()
    except Exception as exc:  # noqa: BLE001
        log.warning("No AI model chain: %s", exc)
        return None
    from langchain_core.messages import HumanMessage, SystemMessage

    content: str | list = user
    if images:
        import base64

        content = [
            {"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(img).decode()}}
            for img in images
        ] + [{"type": "text", "text": user}]
    messages = [
        SystemMessage(content=system + " Respond with one JSON object only, no prose."),
        HumanMessage(content=content),
    ]
    for model_id in chain:
        started = time.perf_counter()
        try:
            client = rt.chat_model(model_id, timeout=timeout)
            if rt.provider_of(model_id) == "anthropic":
                # Claude 5.x thinks before answering and those tokens count
                # against max_tokens; without headroom a long think leaves an
                # empty answer (seen on the article "Short read").
                client = client.bind(max_tokens=max_tokens + THINKING_HEADROOM)
            elif rt.provider_of(model_id) == "google":
                client = client.bind(max_output_tokens=max_tokens)
            message = client.invoke(messages)
            parsed = _extract_json(_text_of(message.content))
            _record(model_id, message, parsed is not None)
            usage = getattr(message, "usage_metadata", None) or {}
            tokens_in, tokens_out = int(usage.get("input_tokens") or 0), int(usage.get("output_tokens") or 0)
            # Thinking is billed as output; log it so its share can be measured.
            thinking = int(((usage.get("output_token_details") or {}).get("reasoning")) or 0)
            cost = rt.estimate_cost(model_id, tokens_in, tokens_out) if (tokens_in or tokens_out) else 0.0
            took = time.perf_counter() - started
            detail = (
                f"{caller} tier={tier} model={model_id.split(':', 1)[-1]} chars_in={size} "
                f"tokens={tokens_in}→{tokens_out}" + (f" (thinking {thinking})" if thinking else "")
                + f" cost=${cost:.5f} {took:.1f}s"
                + (f" images={len(images)}" if images else "")
            )
            if parsed is not None:
                log.info("AI ok %s", detail)
                _last_answer.model = model_id.split(":", 1)[-1]
                return parsed
            log.warning("AI no JSON %s (reply cut off or not JSON; trying next model if any)", detail)
        except Exception as exc:  # noqa: BLE001 - try the fallback model
            with _usage_lock:
                USAGE["failures"] += 1
            log.warning("AI call failed %s model=%s after %.1fs: %s", caller, model_id,
                        time.perf_counter() - started, str(exc)[:300])
    log.error("AI gave no answer for %s (all models failed)", caller)
    return None
