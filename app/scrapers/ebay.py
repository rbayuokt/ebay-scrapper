"""
eBay scraper.

Layout (for notes) read dulu ya bro sis brader cuy:

  Search:    {base}/sch/i.html?_nkw={q}&_pgn={n}&_ipg={ipg}&_sop={sort}
  Category:  {base}/b/-/{cat}?_pgn={n}
  Item:      {base}/itm/{item_id}

eBay rotates HTML class names over time; selectors below favor stable hooks
(role/aria, data-testid, ``s-item__*`` family) and have fallbacks. If a selector
breaks, update the relevant ``_extract_*`` helper - the rest of the pipeline
(pagination, throttling, block detection) is selector-agnostic.
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import quote_plus, urljoin

from app.core.exceptions import NotFoundError, ParseError
from app.core.logging import get_logger
from app.scrapers.base import BaseScraper
from app.schemas.product import (
    PaginatedProducts,
    Price,
    ProductDetail,
    ProductSummary,
)

logger = get_logger(__name__)

_ITEM_ID_RE = re.compile(r"/itm/(?:[^/]+/)?(\d{6,})")
_INT_RE = re.compile(r"\d[\d,]*")
_NUMBER_RE = re.compile(r"[\d][\d.,]*")

# Order matters: longer/more-specific tokens first.
_CURRENCY_TOKENS: tuple[tuple[str, str], ...] = (
    ("AU $", "AUD"), ("AU$", "AUD"),
    ("NZ $", "NZD"), ("NZ$", "NZD"),
    ("CA $", "CAD"), ("CA$", "CAD"), ("C $", "CAD"),
    ("HK $", "HKD"), ("HK$", "HKD"),
    ("SG $", "SGD"), ("SG$", "SGD"), ("S$", "SGD"),
    ("US $", "USD"), ("US$", "USD"),
    ("EUR", "EUR"), ("USD", "USD"), ("GBP", "GBP"), ("JPY", "JPY"),
    ("£", "GBP"), ("€", "EUR"), ("¥", "JPY"),
    ("$", "USD"),
)


class EbayScraper(BaseScraper):
    # ---------------------------- public API ---------------------------- #

    async def search(
        self,
        query: str,
        max_pages: int | None = None,
        per_page: int | None = None,
        sort: str | None = None,
    ) -> PaginatedProducts:
        max_pages = self._cap_pages(max_pages)
        items, pages_scraped, partial, total_estimate = await self._collect(
            self._search_url_for(query, per_page=per_page, sort=sort),
            max_pages=max_pages,
        )
        return PaginatedProducts(
            query=query,
            items=items,
            pages_scraped=pages_scraped,
            total_estimate=total_estimate,
            partial=partial,
        )

    async def category(
        self,
        category_id: str,
        max_pages: int | None = None,
    ) -> PaginatedProducts:
        max_pages = self._cap_pages(max_pages)
        items, pages_scraped, partial, total_estimate = await self._collect(
            self._category_url_for(category_id),
            max_pages=max_pages,
        )
        return PaginatedProducts(
            category_id=category_id,
            items=items,
            pages_scraped=pages_scraped,
            total_estimate=total_estimate,
            partial=partial,
        )

    async def item(self, item_id: str) -> ProductDetail:
        url = f"{self.settings.ebay_base_url}/itm/{item_id}"
        async with self.session():
            response = await self.fetch(url)
        if not response or not response.html_content:
            raise NotFoundError(f"item {item_id} not found")

        title = self._first_text(
            response,
            ["h1.x-item-title__mainTitle span", "h1.it-ttl", "h1[data-testid='x-item-title']"],
        )
        if not title:
            raise NotFoundError(f"item {item_id} not found or detail markup changed")

        price = self._extract_price(response, [".x-price-primary .ux-textspans", "#prcIsum"])
        images = self._extract_image_gallery(response)
        specifications = self._extract_specifications(response)

        return ProductDetail(
            item_id=item_id,
            title=title,
            url=url,
            image_url=images[0] if images else None,
            images=images,
            price=price,
            seller=self._first_text(
                response, [".x-sellercard-atf__info__about-seller a", ".mbg-nw"]
            ),
            condition=self._first_text(
                response, [".x-item-condition-text .ux-textspans", "#vi-itm-cond"]
            ),
            available_quantity=self._extract_int(
                response, [".x-quantity__availability .ux-textspans"]
            ),
            sold_quantity=self._extract_int(
                response, [".x-quantity__availability .ux-textspans--SECONDARY"]
            ),
            description=self._first_text(
                response, ["[data-testid='x-about-this-item']", "#viTabs_0_is"]
            ),
            specifications=specifications,
        )

    async def stream_search(
        self,
        query: str,
        max_pages: int | None = None,
        per_page: int | None = None,
        sort: str | None = None,
    ) -> AsyncIterator[ProductSummary]:
        """Yield products as each page is scraped. Useful for streaming responses."""
        max_pages = self._cap_pages(max_pages)
        url = self._search_url_for(query, per_page=per_page, sort=sort)
        async with self.session():
            for page_num in range(1, max_pages + 1):
                response = await self.fetch(self._with_page(url, page_num))
                for item in self._extract_listing_items(response):
                    yield item
                if not self._has_next_page(response):
                    break
                await self.throttle()

    # ---------------------------- internals ---------------------------- #

    def _cap_pages(self, requested: int | None) -> int:
        if requested is None:
            return self.settings.pagination_default_max_pages
        return max(1, min(requested, self.settings.pagination_hard_max_pages))

    def _search_url_for(
        self, query: str, per_page: int | None = None, sort: str | None = None
    ) -> str:
        params = [f"_nkw={quote_plus(query)}"]
        if per_page:
            params.append(f"_ipg={per_page}")
        if sort:
            params.append(f"_sop={sort}")
        return f"{self.settings.ebay_base_url}/sch/i.html?{'&'.join(params)}"

    def _category_url_for(self, category_id: str) -> str:
        return f"{self.settings.ebay_base_url}/b/-/{category_id}"

    @staticmethod
    def _with_page(url: str, page: int) -> str:
        sep = "&" if "?" in url else "?"
        if "_pgn=" in url:
            return re.sub(r"_pgn=\d+", f"_pgn={page}", url)
        return f"{url}{sep}_pgn={page}"

    async def _collect(
        self, base_url: str, max_pages: int
    ) -> tuple[list[ProductSummary], int, bool, int | None]:
        items: list[ProductSummary] = []
        pages_scraped = 0
        partial = False
        total_estimate: int | None = None

        async with self.session():
            for page_num in range(1, max_pages + 1):
                page_url = self._with_page(base_url, page_num)
                try:
                    response = await self.fetch(page_url)
                except Exception as exc:
                    logger.warning("page %s failed: %s", page_num, exc)
                    partial = True
                    break

                page_items = list(self._extract_listing_items(response))
                if not page_items:
                    logger.info("no items found on page %s, stopping", page_num)
                    break

                items.extend(page_items)
                pages_scraped += 1

                if total_estimate is None:
                    total_estimate = self._extract_total_estimate(response)

                if not self._has_next_page(response):
                    logger.debug("last page reached at %s", page_num)
                    break

                if page_num < max_pages:
                    await self.throttle()

        return items, pages_scraped, partial, total_estimate

    # ---------------------- selectors / extractors ---------------------- #

    def _extract_listing_items(self, response: Any) -> list[ProductSummary]:
        # eBay rolled out a new "s-card" layout in 2025; older regions still
        # ship "s-item". Try the new one first, fall back to the old.
        cards = response.css("li.s-card")
        if not cards:
            cards = response.css("li.s-item") or response.css("ul.srp-results > li")

        out: list[ProductSummary] = []
        for card in cards:
            title = self._first_text(
                card, [".s-card__title span", ".s-card__title", ".s-item__title", "h3"]
            )
            link = self._first_attr(
                card, ["a.s-card__link", "a.s-item__link", "a[href*='/itm/']", "a"], "href"
            )
            if not title or not link:
                continue
            if title.strip().lower() == "shop on ebay":
                continue
            out.append(
                ProductSummary(
                    item_id=self._item_id_from_url(link),
                    title=title.strip(),
                    url=link,
                    image_url=self._first_attr(
                        card,
                        ["img.s-card__image", ".s-card__image img", ".s-item__image img", "img"],
                        "src",
                    ),
                    price=self._extract_price(card, [".s-card__price", ".s-item__price"]),
                    shipping=self._first_text(
                        card, [".s-card__shipping", ".s-item__shipping"]
                    ),
                    condition=self._first_text(
                        card,
                        [".s-card__subtitle", ".SECONDARY_INFO", ".s-item__subtitle"],
                    ),
                    seller=self._first_text(
                        card, [".s-card__seller-info", ".s-item__seller-info-text"]
                    ),
                    location=self._first_text(
                        card, [".s-card__location", ".s-item__location"]
                    ),
                    bids=self._extract_int(
                        card, [".s-card__bids", ".s-item__bids", ".s-item__bidCount"]
                    ),
                )
            )
        return out

    def _has_next_page(self, response: Any) -> bool:
        nxt = self._css_one(response, "a.pagination__next")
        if nxt is None:
            return False
        aria_disabled = (nxt.attrib.get("aria-disabled") or "").lower() == "true"
        href = nxt.attrib.get("href")
        return bool(href) and not aria_disabled

    def _extract_total_estimate(self, response: Any) -> int | None:
        text = self._first_text(
            response, [".srp-controls__count-heading", ".result-count__count-heading"]
        )
        if not text:
            return None
        match = _INT_RE.search(text)
        return int(match.group(0).replace(",", "")) if match else None

    def _extract_image_gallery(self, response: Any) -> list[str]:
        urls: list[str] = []
        seen: set[str] = set()
        for img in response.css(".ux-image-carousel-item img, .image-treatment img"):
            src = img.attrib.get("src") or img.attrib.get("data-src")
            if src and src not in seen:
                seen.add(src)
                urls.append(src)
        return urls

    def _extract_specifications(self, response: Any) -> dict[str, str]:
        specs: dict[str, str] = {}
        for row in response.css(".ux-labels-values"):
            label = self._css_one(row, ".ux-labels-values__labels .ux-textspans")
            value = self._css_one(row, ".ux-labels-values__values .ux-textspans")
            if label is not None and value is not None:
                key = (str(label.text) if label.text else "").strip().rstrip(":")
                val = (str(value.text) if value.text else "").strip()
                if key and val:
                    specs[key] = val
        return specs

    # ------------------------ small helpers ------------------------ #

    @staticmethod
    def _css_one(node: Any, selector: str) -> Any | None:
        """Scrapling's Selector lacks ``css_first``; return first match or None."""
        matches = node.css(selector)
        if not matches:
            return None
        return matches[0]

    @classmethod
    def _first_text(cls, node: Any, selectors: list[str]) -> str | None:
        for sel in selectors:
            el = cls._css_one(node, sel)
            if el is None:
                continue
            text = str(el.text) if el.text else ""
            if not text and hasattr(el, "get_all_text"):
                text = el.get_all_text(strip=True) or ""
            if text:
                return text.strip()
        return None

    @classmethod
    def _first_attr(cls, node: Any, selectors: list[str], attr: str) -> str | None:
        for sel in selectors:
            el = cls._css_one(node, sel)
            if el is None:
                continue
            val = el.attrib.get(attr)
            if val:
                return val
        return None

    @classmethod
    def _extract_price(cls, node: Any, selectors: list[str]) -> Price:
        raw = cls._first_text(node, selectors)
        if not raw:
            return Price()
        currency: str | None = None
        for token, code in _CURRENCY_TOKENS:
            if token in raw:
                currency = code
                break
        match = _NUMBER_RE.search(raw)
        value: float | None = None
        if match:
            try:
                value = float(match.group(0).replace(",", ""))
            except ValueError:
                value = None
        return Price(raw=raw, value=value, currency=currency)

    @classmethod
    def _extract_int(cls, node: Any, selectors: list[str]) -> int | None:
        text = cls._first_text(node, selectors)
        if not text:
            return None
        match = _INT_RE.search(text)
        return int(match.group(0).replace(",", "")) if match else None

    @staticmethod
    def _item_id_from_url(url: str) -> str | None:
        match = _ITEM_ID_RE.search(url)
        return match.group(1) if match else None
