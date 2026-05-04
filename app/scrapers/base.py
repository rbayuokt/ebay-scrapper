import asyncio
import random
from contextlib import asynccontextmanager
from typing import Any

from scrapling.fetchers import AsyncFetcher, AsyncStealthySession

from app.core.config import Settings, get_settings
from app.core.exceptions import BlockedError, FetchError
from app.core.logging import get_logger

logger = get_logger(__name__)


_BLOCK_INDICATORS = (
    "Pardon Our Interruption",
    "Please verify yourself",
    "captcha",
    "/splashui/captcha",
)


class BaseScraper:
    """
    Provides shared anti-blocking behavior:
      - Default fetch path is TLS-impersonated HTTP (fast, avoids JS-based
        bot fingerprinting that browser-based stealth still trips on Akamai).
      - Stealthy browser is the fallback for sites that need JS execution
        or Cloudflare-style challenges. Toggle with ``SCRAPE_USE_STEALTH``.
      - Randomized delays between paginated requests.
      - Block-page detection (403/429/captcha markers).
    """

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self._stealth_session: AsyncStealthySession | None = None

    async def fetch(self, url: str, **overrides: Any):
        """
        Fetch via the configured default path. On a detected block, optionally
        wait and retry once - eBay's SplashUI challenge often clears with a
        single long backoff.
        """
        attempts = self.settings.retry_max_attempts if self.settings.retry_on_block else 1
        last_exc: BlockedError | None = None
        for attempt in range(1, attempts + 1):
            try:
                if self.settings.scrape_use_stealth:
                    return await self.fetch_stealth(url, **overrides)
                return await self.fetch_fast(url, **overrides)
            except BlockedError as exc:
                last_exc = exc
                if attempt >= attempts:
                    break
                logger.warning(
                    "blocked on attempt %s/%s: %s - backing off %.1fs",
                    attempt, attempts, exc, self.settings.retry_block_backoff_sec,
                )
                await asyncio.sleep(self.settings.retry_block_backoff_sec)
        assert last_exc is not None
        raise last_exc

    @asynccontextmanager
    async def session(self):
        """
        Open a session aligned with the configured fetch path.

        For the stealth path this opens a real browser session for connection
        reuse; for the fast path it's a no-op context (curl_cffi has its own
        connection pooling per-call).
        """
        if self.settings.scrape_use_stealth:
            async with self.stealth_session() as s:
                yield s
        else:
            yield None

    @asynccontextmanager
    async def stealth_session(self):
        """Open a stealthy browser session and reuse it across calls."""
        kwargs: dict[str, Any] = {
            "headless": self.settings.scrape_headless,
            "block_ads": self.settings.scrape_block_ads,
            "disable_resources": self.settings.scrape_disable_resources,
            "humanize": True,
        }
        if self.settings.proxy_url:
            kwargs["proxy"] = self.settings.proxy_url

        session = AsyncStealthySession(**kwargs)
        await session.__aenter__()
        try:
            self._stealth_session = session
            yield session
        finally:
            self._stealth_session = None
            await session.__aexit__(None, None, None)

    async def fetch_stealth(self, url: str, **overrides: Any):
        """Fetch using the stealth browser. Reuses an open session if present."""
        fetch_kwargs: dict[str, Any] = {
            "google_search": True,
            "network_idle": True,
            "timeout": self.settings.scrape_timeout_ms,
        }
        fetch_kwargs.update(overrides)

        try:
            if self._stealth_session is not None:
                response = await self._stealth_session.fetch(url, **fetch_kwargs)
            else:
                async with self.stealth_session() as session:
                    response = await session.fetch(url, **fetch_kwargs)
        except Exception as exc:
            raise FetchError(f"stealth fetch failed for {url}: {exc}") from exc

        self._guard_block(response, url)
        return response

    async def fetch_fast(self, url: str, **overrides: Any):
        """
        Fetch with TLS-impersonated HTTP request. Faster but less robust.
        Use this for endpoints we know won't trigger eBay's interstitials.
        """
        kwargs: dict[str, Any] = {
            "impersonate": "chrome",
            "stealthy_headers": True,
            "timeout": self.settings.scrape_timeout_ms / 1000,
        }
        kwargs.update(overrides)
        if self.settings.proxy_url:
            kwargs["proxy"] = self.settings.proxy_url

        try:
            response = await AsyncFetcher.get(url, **kwargs)
        except Exception as exc:
            raise FetchError(f"fast fetch failed for {url}: {exc}") from exc

        self._guard_block(response, url)
        return response

    @staticmethod
    def _guard_block(response: Any, url: str) -> None:
        status = getattr(response, "status", None)
        if status and status >= 500:
            raise FetchError(f"upstream {status} from {url}")
        if status in (403, 429):
            raise BlockedError(f"blocked by eBay ({status}) at {url}")

        try:
            html = response.html_content[:4000] if hasattr(response, "html_content") else ""
        except Exception:
            html = ""
        if any(indicator.lower() in html.lower() for indicator in _BLOCK_INDICATORS):
            raise BlockedError(f"block/captcha page detected at {url}")

    async def throttle(self) -> None:
        delay = random.uniform(
            self.settings.pagination_min_delay_sec,
            self.settings.pagination_max_delay_sec,
        )
        logger.debug("throttling for %.2fs", delay)
        await asyncio.sleep(delay)
