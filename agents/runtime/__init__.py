"""Shared runtime for every Arihant Desk agent job.

Before this package existed, each agent carried its own copy of model-name
parsing, key handling, client construction and timeouts. They drifted: one
accepted a bare Claude name, the other did not; one checked the key, the other
trusted it. Everything now calls in here.

Typical use::

    from .runtime import chat_model, model_chain, invoke_agent, UsageTracker

    chain = model_chain(primary=[...], fallback=[...])
    agent = create_deep_agent(model=chat_model(chain[0]), ...)
    tracker = UsageTracker()
    result = invoke_agent(agent, messages, tracker=tracker)
    tracker.as_dict(chain[0])   # tokens + estimated cost
"""

from .contracts import (
    ArticleBrief,
    BrokerageBrief,
    ClassifyStoriesResult,
    NewsFilterSpec,
    SmartNewsReport,
    StoryBrief,
    StoryClassification,
)
from .llm import (
    MODEL_TIMEOUT,
    UsageTracker,
    any_model_key,
    anthropic_key,
    build_model_chain,
    chat_model,
    claude_available,
    claude_model,
    estimate_cost,
    first_usable,
    invoke_agent,
    normalise_model,
    provider_of,
)

__all__ = [
    "ArticleBrief",
    "BrokerageBrief",
    "ClassifyStoriesResult",
    "MODEL_TIMEOUT",
    "NewsFilterSpec",
    "SmartNewsReport",
    "StoryBrief",
    "StoryClassification",
    "UsageTracker",
    "any_model_key",
    "anthropic_key",
    "build_model_chain",
    "chat_model",
    "claude_available",
    "claude_model",
    "estimate_cost",
    "first_usable",
    "invoke_agent",
    "normalise_model",
    "provider_of",
]
