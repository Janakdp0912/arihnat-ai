"""Exchange-only news, enforced for every database read.

With NEWS_SOURCES=exchanges, stories stored earlier from other publishers stay
in the database but no screen, AI step or ranking can see them. The filter is
added to every ORM read of NewsItem, so a new query cannot forget it.

Code that must see every row (retention, the duplicate-hash check before an
insert) passes ``.execution_options(all_news=True)``.
"""
from __future__ import annotations

from sqlalchemy import event
from sqlalchemy.orm import ORMExecuteState, Session, with_loader_criteria

from .models import NewsItem
from .sources import EXCHANGE_FEEDS, exchanges_only

_KEYS = tuple(feed.key for feed in EXCHANGE_FEEDS)


@event.listens_for(Session, "do_orm_execute")
def _only_exchange_news(state: ORMExecuteState) -> None:
    if not state.is_select or state.execution_options.get("all_news") or not exchanges_only():
        return
    state.statement = state.statement.options(
        with_loader_criteria(NewsItem, NewsItem.source_key.in_(_KEYS), include_aliases=True)
    )
