from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = "ebay-scrapper"
    environment: str = Field(default="development")
    log_level: str = Field(default="INFO")

    api_host: str = "0.0.0.0"
    api_port: int = 8000
    api_prefix: str = "/api/v1"

    ebay_base_url: str = "https://www.ebay.co.uk"
    ebay_locale: str = "en-GB"

    scrape_use_stealth: bool = False
    scrape_headless: bool = True
    scrape_timeout_ms: int = 30_000
    scrape_block_ads: bool = True
    scrape_disable_resources: bool = True

    pagination_default_max_pages: int = 5
    pagination_hard_max_pages: int = 20
    pagination_min_delay_sec: float = 3.0
    pagination_max_delay_sec: float = 7.0

    retry_on_block: bool = True
    retry_block_backoff_sec: float = 30.0
    retry_max_attempts: int = 2

    cache_enabled: bool = True
    cache_ttl_seconds: int = 60 * 60
    db_url: str = "sqlite+aiosqlite:///./data/ebay.db"

    proxy_url: str | None = None

    @property
    def data_dir(self) -> Path:
        return Path("./data").resolve()


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    settings = Settings()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    return settings
