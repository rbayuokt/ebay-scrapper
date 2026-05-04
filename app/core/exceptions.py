class ScraperError(Exception):
    """Base class for scraper-related errors."""


class FetchError(ScraperError):
    """Raised when the underlying fetch fails (network, timeout, blocked)."""


class ParseError(ScraperError):
    """Raised when the page is fetched but cannot be parsed as expected."""


class BlockedError(FetchError):
    """Raised when eBay returns a captcha / block page."""


class NotFoundError(ScraperError):
    """Raised when a requested resource (item id, category) does not exist."""
