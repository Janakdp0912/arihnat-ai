"""LangChain / deepagents integration for Arihant Desk.

Public helpers:

- ``agents.tools.TOOLS`` — read-only news tools the agent may call.
- ``agents.tools.BROKERAGE_TOOLS`` — tools for the brokerage report agent.
- ``agents.news_agent.build_news_agent`` — the configured news agent.
- ``agents.brokerage_agent.build_brokerage_agent`` — the brokerage agent.
"""

from .brokerage_agent import (
    BrokerageBrief,
    build_brokerage_agent,
    cached_summary,
    run_report_agent,
)
from .news_agent import build_news_agent, newsAgent, run_smart_news
from .tools import BROKERAGE_TOOLS, TOOLS

__all__ = [
    "TOOLS",
    "BROKERAGE_TOOLS",
    "BrokerageBrief",
    "build_news_agent",
    "build_brokerage_agent",
    "cached_summary",
    "newsAgent",
    "run_report_agent",
    "run_smart_news",
]
