"""Model selection, client construction, budgeted invocation and cost tracking.

Design rules:

* A model name is always ``provider:model`` internally. Bare names stay
  supported for convenience: a name starting with ``claude-`` becomes
  ``anthropic:...``; anything else becomes ``google_genai:...``.
* Claude is only offered when the configured key actually looks like one. A
  malformed key would otherwise cost a guaranteed 401 on every single run.
* Every model call goes through :func:`invoke_agent`, so timeouts, recursion
  limits and usage accounting are identical everywhere.
"""

from __future__ import annotations

import logging
import os
import threading
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from typing import Iterable, Optional

from langchain_core.callbacks import BaseCallbackHandler

log = logging.getLogger(__name__)

#: A single model request never waits longer than this.
MODEL_TIMEOUT = 45
#: A whole agent run (several model calls) is capped here.
DEFAULT_HARD_TIMEOUT = 120
DEFAULT_TEMPERATURE = 0.1

ANTHROPIC_KEY_PREFIX = "sk-ant-"
PLACEHOLDER_MARKERS = ("PASTE_YOUR_KEY", "YOUR_KEY", "REPLACE_ME")

#: USD per million tokens (input, output). Only used by the cost meter, so an
#: approximation is fine; the token counts themselves are exact.
# Most specific prefix first: the first match wins.
_PRICING: dict[str, tuple[float, float]] = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-opus-5-5": (4.0, 20.0),
    "claude-opus-5": (5.0, 25.0),
    "claude-sonnet-5": (2.0, 10.0),  # Sonnet 5 and 5.5
    "claude-opus": (5.0, 25.0),
    "claude-sonnet": (3.0, 15.0),
    "claude-haiku": (1.0, 5.0),
    "gemini": (0.30, 2.50),
}
_FALLBACK_PRICING = (3.0, 15.0)

_warned_invalid_key = False


# --------------------------------------------------------------------------- #
# Model names and providers
# --------------------------------------------------------------------------- #
def normalise_model(raw: str | None, default: str = "") -> str:
    """Return a canonical ``provider:model`` string."""
    value = (raw or "").strip() or (default or "").strip()
    if not value:
        return "google_genai:gemini-3.5-flash"
    if ":" in value:
        return value
    lowered = value.lower()
    if lowered.startswith(("claude-", "claude/")):
        return f"anthropic:{value.removeprefix('claude/')}"
    return f"google_genai:{value}"


def provider_of(model_id: str) -> str:
    if model_id.startswith("anthropic:"):
        return "anthropic"
    if model_id.startswith("google_genai:"):
        return "google"
    return "other"


# --------------------------------------------------------------------------- #
# Keys
# --------------------------------------------------------------------------- #
def anthropic_key() -> str:
    from ..env import load_local_env

    load_local_env()
    return (os.getenv("ANTHROPIC_API_KEY") or "").strip()


def google_key() -> str:
    from ..env import load_local_env

    load_local_env()
    return (os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY") or "").strip()


def _usable_key(value: str) -> bool:
    if not value:
        return False
    return not any(marker in value.upper() for marker in PLACEHOLDER_MARKERS)


def claude_available() -> bool:
    """True only when a plausible Anthropic key is configured.

    Logs once, not per call: a bad key should be obvious in the log but must not
    flood it on every story.
    """
    global _warned_invalid_key

    key = anthropic_key()
    if not _usable_key(key):
        return False
    if not key.startswith(ANTHROPIC_KEY_PREFIX):
        if not _warned_invalid_key:
            log.warning(
                "ANTHROPIC_API_KEY does not look like an Anthropic key "
                "(expected the %r prefix). Claude models will be skipped and the "
                "Gemini fallback used instead.",
                ANTHROPIC_KEY_PREFIX,
            )
            _warned_invalid_key = True
        return False
    return True


def claude_model(env_var: str) -> str:
    """Read a Claude model env var, but only when Claude is actually usable."""
    if not claude_available():
        return ""
    from ..env import load_local_env

    load_local_env()
    return (os.getenv(env_var) or "").strip()


def any_model_key() -> bool:
    """True when at least one provider can be called."""
    return claude_available() or _usable_key(google_key())


# --------------------------------------------------------------------------- #
# Chains
# --------------------------------------------------------------------------- #
def first_usable(
    candidates: Iterable[str | None], default: str
) -> str:
    """First candidate that can actually run, else the default.

    Empty strings are skipped. Anthropic candidates are skipped when the key is
    missing or malformed, which is what makes the Gemini fallback automatic.
    """
    for raw in candidates:
        value = (raw or "").strip()
        if not value:
            continue
        model_id = normalise_model(value)
        if provider_of(model_id) == "anthropic" and not claude_available():
            continue
        return model_id
    return normalise_model(default)


def build_model_chain(
    *,
    primary: Iterable[str | None],
    fallback: Iterable[str | None],
    default_primary: str,
    default_fallback: str,
) -> list[str]:
    """One primary model plus at most one fallback, de-duplicated."""
    chosen = first_usable(primary, default_primary)
    backup = first_usable(fallback, default_fallback)
    return [chosen] if backup == chosen else [chosen, backup]


# --------------------------------------------------------------------------- #
# Clients
# --------------------------------------------------------------------------- #
def chat_model(
    model_id: str,
    *,
    timeout: float = MODEL_TIMEOUT,
    temperature: Optional[float] = None,
):
    """Provider-aware LangChain client with a hard request timeout.

    Explicit clients matter: a bare provider string lets the SDK retry and wait
    for minutes, which is what once pushed a single report past the API timeout.

    ``temperature`` is only sent when the caller asks for it. Claude 5.x rejects
    the parameter outright ("temperature is deprecated for this model"), so
    leaving it unset is the safe default; Gemini keeps a low value.
    """
    from ..env import load_local_env

    load_local_env()
    if model_id.startswith("anthropic:"):
        from langchain_anthropic import ChatAnthropic

        kwargs = {
            "model": model_id.split(":", 1)[1],
            "timeout": timeout,
            "max_retries": 0,
        }
        if temperature is not None:
            kwargs["temperature"] = temperature
        return ChatAnthropic(**kwargs)
    if model_id.startswith("google_genai:"):
        from langchain_google_genai import ChatGoogleGenerativeAI

        return ChatGoogleGenerativeAI(
            model=model_id.split(":", 1)[1],
            timeout=timeout,
            max_retries=0,
            temperature=DEFAULT_TEMPERATURE if temperature is None else temperature,
        )
    # Unknown provider: hand the string back so LangChain can resolve it.
    return model_id


# --------------------------------------------------------------------------- #
# Usage tracking
# --------------------------------------------------------------------------- #
class UsageTracker(BaseCallbackHandler):
    """Collect token usage from every model call inside one agent run."""

    raise_error = False

    def __init__(self) -> None:
        self.input_tokens = 0
        self.output_tokens = 0
        self.calls = 0
        self.models: set[str] = set()
        self._lock = threading.Lock()

    def on_llm_start(self, serialized, prompts, **kwargs) -> None:  # noqa: D102
        with self._lock:
            self.calls += 1
            name = ""
            if isinstance(serialized, dict):
                name = str(serialized.get("name") or serialized.get("id") or "")
            if name:
                self.models.add(name)

    def on_chat_model_start(self, serialized, messages, **kwargs) -> None:  # noqa: D102
        with self._lock:
            self.calls += 1
            name = ""
            if isinstance(serialized, dict):
                name = str(serialized.get("name") or serialized.get("id") or "")
            if name:
                self.models.add(name)

    def on_llm_end(self, response, **kwargs) -> None:  # noqa: D102
        input_tokens = 0
        output_tokens = 0

        for batch in getattr(response, "generations", None) or []:
            for generation in batch or []:
                message = getattr(generation, "message", None)
                usage = getattr(message, "usage_metadata", None) or {}
                if usage:
                    input_tokens += int(usage.get("input_tokens") or 0)
                    output_tokens += int(usage.get("output_tokens") or 0)

        if not input_tokens and not output_tokens:
            payload = getattr(response, "llm_output", None) or {}
            for key in ("usage", "usage_metadata", "token_usage"):
                usage = payload.get(key) or {}
                if not isinstance(usage, dict):
                    continue
                input_tokens += int(
                    usage.get("input_tokens")
                    or usage.get("prompt_tokens")
                    or usage.get("prompt_token_count")
                    or 0
                )
                output_tokens += int(
                    usage.get("output_tokens")
                    or usage.get("completion_tokens")
                    or usage.get("candidates_token_count")
                    or 0
                )

        with self._lock:
            self.input_tokens += input_tokens
            self.output_tokens += output_tokens

    # -- reporting ---------------------------------------------------------- #
    def as_dict(self, model_id: str = "") -> dict:
        return {
            "model": model_id,
            "calls": self.calls,
            "tokens_in": self.input_tokens,
            "tokens_out": self.output_tokens,
            "cost_usd": estimate_cost(model_id, self.input_tokens, self.output_tokens),
        }


def estimate_cost(model_id: str, tokens_in: int, tokens_out: int) -> float:
    """Approximate USD cost for one run. Token counts are exact, prices are not."""
    lowered = (model_id or "").lower()
    in_price, out_price = _FALLBACK_PRICING
    for prefix, price in _PRICING.items():
        if prefix in lowered:
            in_price, out_price = price
            break
    cost = (tokens_in / 1_000_000) * in_price + (tokens_out / 1_000_000) * out_price
    return round(cost, 6)


# --------------------------------------------------------------------------- #
# Invocation
# --------------------------------------------------------------------------- #
def invoke_agent(
    agent,
    messages: list[dict],
    *,
    recursion_limit: int = 12,
    timeout: Optional[float] = None,
    tracker: Optional[UsageTracker] = None,
) -> dict:
    """Run an agent with a hard wall-clock cap and usage collection.

    ``ThreadPoolExecutor`` is used because the LangChain call is synchronous;
    the caller gets a real timeout instead of a hung request.
    """
    tracker = tracker or UsageTracker()
    limit = timeout or DEFAULT_HARD_TIMEOUT
    pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="agent-run")
    try:
        future = pool.submit(
            agent.invoke,
            {"messages": messages},
            {"recursion_limit": recursion_limit, "callbacks": [tracker]},
        )
        return future.result(timeout=limit)
    except FutureTimeout as exc:
        raise TimeoutError(f"Agent run exceeded {limit:.0f}s") from exc
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
