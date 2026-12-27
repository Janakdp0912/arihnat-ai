from pathlib import Path
from functools import lru_cache

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    database_url: str = "postgresql+psycopg://postgres@127.0.0.1:5433/stocknews"
    # Start the bundled local PostgreSQL automatically when it is not running.
    # Set false when DATABASE_URL points at a remote/managed Postgres.
    pg_autostart: bool = True
    # Extra browser origins allowed to call the API (comma separated). Not needed
    # when the backend serves the built frontend itself.
    cors_origins: str = ""
    # Angel One SmartAPI, for NSE/BSE watchlist prices. All four or none.
    angelone_api_key: str = ""
    angelone_client_code: str = ""
    angelone_pin: str = ""
    angelone_totp_secret: str = ""
    # Where news comes from: "exchanges" = only NSE and BSE official feeds;
    # "all" = publishers, Google News and article search as well (adds US news).
    news_sources: str = "exchanges"
    # Make price forecasts for high-impact stories before anyone opens them.
    forecast_prepare: bool = True
    # Sunday 23:59 IST: delete stories older than Friday's market close (backed up first).
    weekly_wipe_enabled: bool = True
    # Where share prices come from. "angelone": Angel One only (NSE/BSE; other
    # markets show no price). "any": Yahoo Finance may fill the gaps.
    price_source: str = "angelone"
    # Shared login password; empty leaves the app open (local use only).
    app_password: str = ""
    llm_api_key: str = ""
    llm_model: str = "gpt-4o-mini"
    llm_enabled: bool = True
    schedule_enabled: bool = True
    schedule_hour: int = 7
    schedule_minute: int = 30
    max_items_per_feed: int = 15
    # Auto-summaries: every few minutes, the news agent summarises the newest
    # stories that have none yet. Runs only while an exchange session is open.
    auto_summary_enabled: bool = False
    auto_summary_interval_minutes: int = 3
    auto_summary_limit: int = 2
    # Seven-day news retention (Option A): each market expires its own news at
    # local midnight. Saved live-session headers are kept.
    retention_enabled: bool = True
    retention_days: int = 7

    @field_validator("database_url")
    @classmethod
    def _driver(cls, value: str) -> str:
        """Managed hosts hand out ``postgres://`` / ``postgresql://`` URLs; SQLAlchemy
        needs the psycopg 3 driver spelled out."""
        value = value.strip()
        for prefix in ("postgres://", "postgresql://"):
            if value.startswith(prefix):
                return "postgresql+psycopg://" + value[len(prefix):]
        return value

    @model_validator(mode="after")
    def _no_local_server_for_remote_db(self):
        # The bundled server is only for a database on this machine.
        host = self.database_url.split("@")[-1].split("/")[0].split(":")[0]
        if host not in ("127.0.0.1", "localhost", ""):
            self.pg_autostart = False
        return self


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    if settings.database_url.startswith("sqlite:///"):
        db_path = Path(settings.database_url.removeprefix("sqlite:///"))
        db_path.parent.mkdir(parents=True, exist_ok=True)
    return settings


settings = get_settings()
