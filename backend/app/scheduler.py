import logging

from apscheduler.schedulers.background import BackgroundScheduler

from .auto_summary import run_auto_summaries
from .logging_setup import job
from .config import settings
from .live_session_jobs import save_closed_sessions
from .pipeline import ai_label_job, run_pipeline_sync
from .article_text import article_job
from .filings import filing_job
from .monitor import run_monitor
from .prediction import prepare_job, score_job
from .weekly_wipe import wipe_job
from .nse_master import refresh_nse_master
from .research.runner import run_research
from .retention import run_retention

log = logging.getLogger(__name__)
_scheduler: BackgroundScheduler | None = None


def start_scheduler() -> BackgroundScheduler | None:
    global _scheduler
    if not settings.schedule_enabled or _scheduler is not None:
        return _scheduler
    # The daily pipeline also builds the morning list, so both must run at the
    # exchange's morning time, not 07:30 UTC (which is 13:00 IST).
    _scheduler = BackgroundScheduler(timezone="Asia/Kolkata")
    _scheduler.add_job(
        job("daily_pipeline", run_pipeline_sync),
        trigger="cron",
        day_of_week="mon-fri",
        hour=settings.schedule_hour,
        minute=settings.schedule_minute,
        id="daily_stock_pipeline",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    if settings.auto_summary_enabled:
        _scheduler.add_job(
            job("auto_summaries", run_auto_summaries, quiet_when_idle=True),
            trigger="interval",
            minutes=max(1, settings.auto_summary_interval_minutes),
            id="auto_news_summaries",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
    # The AI labels new stories and brokerage reports in small batches, and
    # retries anything left "AI pending" after a failed call.
    _scheduler.add_job(
        job("ai_label", ai_label_job, quiet_when_idle=True),
        trigger="interval",
        minutes=2,
        id="ai_label_pending",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    _scheduler.add_job(
        job("live_sessions", save_closed_sessions, quiet_when_idle=True),
        trigger="interval",
        minutes=5,
        id="save_live_sessions",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    if settings.retention_enabled:
        # Each market expires its own news just after local midnight. Running
        # twice is harmless: the second pass finds nothing to delete.
        for zone, job_id in (("Asia/Kolkata", "retention_india"), ("America/New_York", "retention_us")):
            _scheduler.add_job(
                job("retention", run_retention),
                trigger="cron",
                hour=0,
                minute=5,
                timezone=zone,
                id=job_id,
                replace_existing=True,
                max_instances=1,
                coalesce=True,
            )
    # Read the publisher's article for opened and high/medium-impact stories.
    _scheduler.add_job(
        job("read_articles", article_job, quiet_when_idle=True),
        trigger="interval",
        minutes=5,
        id="read_articles",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    # Exchange filings not read as they arrived (slow files, restarts).
    _scheduler.add_job(
        job("read_filings", filing_job, quiet_when_idle=True),
        trigger="interval",
        minutes=1,
        id="read_filings",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    # Sunday night: clear the week's news, keeping Friday's close onward.
    _scheduler.add_job(
        job("weekly_wipe", wipe_job),
        trigger="cron",
        day_of_week="sun",
        hour=23,
        minute=59,
        timezone="Asia/Kolkata",
        id="weekly_wipe",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=6 * 3600,  # still runs if the machine was asleep at midnight
    )
    # Forecasts for high-impact stories, ready before anyone opens them.
    _scheduler.add_job(
        job("prepare_forecasts", prepare_job, quiet_when_idle=True),
        trigger="interval",
        minutes=1,
        id="prepare_forecasts",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    # What actually happened after each price forecast whose timeframe has passed.
    _scheduler.add_job(
        job("score_forecasts", score_job),
        trigger="interval",
        hours=1,
        id="score_forecasts",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    # News alerts for the stocks the user follows.
    _scheduler.add_job(
        job("monitor", run_monitor, quiet_when_idle=True),
        trigger="interval",
        minutes=3,
        id="stock_monitor",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    # News for every section (Generic, Tracked, Preferred), caught as soon as
    # it is published: each source is polled on its own clock (news_poller).
    from .news_poller import TICK_SECONDS, poll_job

    _scheduler.add_job(
        job("news_poller", poll_job, quiet_when_idle=True),
        trigger="interval",
        seconds=TICK_SECONDS,
        id="news_poller",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    # Brokerage reports soon after they appear (the daily runs do the deeper search).
    from .research.watch import TICK_MINUTES, watch_job

    _scheduler.add_job(
        job("brokerage_watch", watch_job, quiet_when_idle=True),
        trigger="interval",
        minutes=TICK_MINUTES,
        id="brokerage_watch",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    # NSE's full equity list, refreshed before the India open.
    _scheduler.add_job(
        job("nse_master", refresh_nse_master),
        trigger="cron",
        hour=6,
        minute=30,
        id="nse_equity_list",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=6 * 3600,
    )
    # Brokerage research reports. The morning run searches broker sites (the
    # costly part); the evening run only imports news calls and retries.
    _scheduler.add_job(
        job("research", run_research),
        trigger="cron",
        hour=19,
        minute=30,
        kwargs={"trigger": "schedule", "search": False},
        id="research_reports_evening",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )
    # 06:45 so the morning's calls are read before the 07:30 Morning list.
    _scheduler.add_job(
        job("research", run_research),
        trigger="cron",
        hour=6,
        minute=45,
        id="research_reports",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )
    _scheduler.start()
    for entry in _scheduler.get_jobs():
        log.info("Scheduled %s: next run %s", entry.id, entry.next_run_time)
    return _scheduler


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None
