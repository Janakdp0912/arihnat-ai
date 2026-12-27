"""Clearly labelled sample data so the dashboard is usable before the first
live fetch. Every row carries a [DEMO] marker and is_demo=True.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import BrokerageAction, BrokerageReport, BrokerageSource, NewsItem

DEMO_NEWS = [
    ("INDIA", "nse_announcements", "NSE", "[DEMO] Reliance Industries announces Rs 18,000 crore share buyback; board approves tender offer", "Reliance Industries said its board has approved a buyback of shares worth Rs 18,000 crore through the tender offer route. The company expects the buyback to be completed in the next four months."),
    ("INDIA", "in_results", "Economic Times", "[DEMO] HDFC Bank Q3 profit beats estimates, raises full-year loan growth guidance", "HDFC Bank reported quarterly profit above analyst estimates and raised its loan growth guidance for the full year, citing stronger retail demand."),
    ("INDIA", "in_deals", "Moneycontrol", "[DEMO] Tata Motors wins Rs 4,500 crore electric bus order from state transport agency", "Tata Motors has bagged a Rs 4,500 crore order to supply electric buses, a material new deal for its commercial vehicles business."),
    ("INDIA", "in_policy", "Business Standard", "[DEMO] SEBI proposes tighter disclosure norms for promoter stake sales via OFS", "Markets regulator SEBI proposed new disclosure requirements for open offer for sale transactions by promoters, according to a consultation paper."),
    ("US", "us_buyback", "Reuters", "[DEMO] Nvidia expands share repurchase programme by $50 billion", "Nvidia said its board authorised an additional $50 billion in share repurchases after a strong quarter."),
    ("US", "us_guidance", "Bloomberg", "[DEMO] Microsoft beats earnings estimates and lifts guidance on cloud growth", "Microsoft posted quarterly results ahead of Wall Street expectations and raised its revenue outlook on stronger Azure growth."),
    ("US", "us_policy", "CNBC", "[DEMO] Federal Reserve signals rate cut; bank stocks react", "The Federal Reserve indicated a possible rate cut at its next meeting, prompting a mixed reaction across bank stocks."),
    ("US", "us_ma", "Wall Street Journal", "[DEMO] Boeing downgraded on delayed 737 deliveries", "Boeing faces another downgrade as regulators delay approval for increased 737 production rates."),
]

DEMO_BROKERAGE = [
    ("INDIA", "Morgan Stanley", "[DEMO] Morgan Stanley upgrades Reliance Industries to Overweight, target Rs 3,200", "Morgan Stanley upgraded Reliance Industries to Overweight from Equal-weight and raised its price target to Rs 3,200, citing refining margins."),
    ("INDIA", "HDFC Securities", "[DEMO] HDFC Securities initiates Buy on Tata Motors, target Rs 1,100", "HDFC Securities initiated coverage on Tata Motors with a Buy rating and a target price of Rs 1,100."),
    ("INDIA", "Jefferies", "[DEMO] Jefferies downgrades Infosys to Underperform", "Jefferies downgraded Infosys to Underperform from Hold, citing a weak deal pipeline."),
    ("US", "Goldman Sachs", "[DEMO] Goldman Sachs adds Nvidia to buy list, raises target to $220", "Goldman Sachs added Nvidia to its buy list and raised the price target to $220."),
    ("US", "Jpmorgan", "[DEMO] JPMorgan downgrades Boeing to Underweight", "JPMorgan downgraded Boeing to Underweight from Neutral on production delays."),
    ("INDIA", "Motilal Oswal", "[DEMO] Motilal Oswal maintains Buy on HDFC Bank, raises target", "Motilal Oswal maintained its Buy rating on HDFC Bank and raised the target price following strong quarterly results."),
]


def seed_demo(db: Session) -> dict:
    now = datetime.utcnow()
    news_existing = set(db.execute(
        select(NewsItem.content_hash).execution_options(all_news=True)
    ).scalars().all())
    news_added = 0
    for i, (market, key, source, title, body) in enumerate(DEMO_NEWS):
        h = f"demo-news-{i}"
        if h in news_existing:
            continue
        db.add(NewsItem(
            source_key=key, source_name=source, url=f"https://example.invalid/demo/news/{i}",
            title=title, body=body, market=market,
            published_at=now - timedelta(hours=2 + i * 5), content_hash=h, is_demo=True,
        ))
        news_added += 1

    sources = {s.name.lower(): s for s in db.execute(select(BrokerageSource)).scalars()}
    report_existing = set(db.execute(select(BrokerageReport.content_hash)).scalars().all())
    report_added = 0
    action_added = 0
    for i, (market, broker, title, summary) in enumerate(DEMO_BROKERAGE):
        rh = f"demo-report-{i}"
        source = sources.get(broker.lower())
        if not source:
            source = BrokerageSource(name=broker, market=market, access_mode="public", query="demo")
            db.add(source)
            db.flush()
            sources[broker.lower()] = source
        if rh not in report_existing:
            report = BrokerageReport(
                source_id=source.id, title=title, url=f"https://example.invalid/demo/report/{i}",
                summary=summary, published_at=now - timedelta(hours=3 + i * 4),
                content_hash=rh, is_demo=True,
            )
            db.add(report)
            db.flush()
            report_added += 1
            is_buy = "upgrade" in title.lower() or "initiates" in title.lower() or "adds" in title.lower() or "maintains buy" in title.lower()
            is_sell = "downgrade" in title.lower()
            db.add(BrokerageAction(
                report_id=report.id, broker=broker, market=market,
                ticker_symbol={"Morgan Stanley": "RELIANCE", "HDFC Securities": "TATAMOTORS",
                               "Jefferies": "INFOSYS", "Goldman Sachs": "NVDA",
                               "Jpmorgan": "BA", "Motilal Oswal": "HDFCBANK"}.get(broker, ""),
                action="upgrade" if "upgrade" in title.lower() else "downgrade" if is_sell else "initiate" if "initiates" in title.lower() else "maintain",
                old_rating="Equal-weight" if "upgrade" in title.lower() else "Hold" if is_sell else "",
                new_rating="Buy" if is_buy else "Sell" if is_sell else "Buy",
                old_target=None,
                new_target=3200 if "3,200" in title else 220 if "$220" in title else None,
                thesis=summary, reasoning="[DEMO] Sample brokerage action for interface preview.",
                is_new_buy=is_buy, is_downgrade_sell=is_sell, target_changed=False,
                source_kind="demo", detected_at=now - timedelta(hours=3 + i * 4),
            ))
            action_added += 1
    db.commit()
    return {"demo_news_added": news_added, "demo_reports_added": report_added, "demo_actions_added": action_added}
