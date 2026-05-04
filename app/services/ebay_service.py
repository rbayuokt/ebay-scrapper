from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.scrapers.ebay import EbayScraper
from app.schemas.product import (
    ItemResponse,
    PaginatedProducts,
    ProductDetail,
)
from app.services.cache import Cache, make_key

logger = get_logger(__name__)


class EbayService:
    """Orchestrates scraping + caching. Endpoints depend on this, not the scraper."""

    NS_SEARCH = "search"
    NS_CATEGORY = "category"
    NS_ITEM = "item"

    def __init__(self, session: AsyncSession) -> None:
        self.cache = Cache(session)
        self.scraper = EbayScraper()

    async def search(
        self,
        query: str,
        max_pages: int = 5,
        per_page: int | None = None,
        sort: str | None = None,
        use_cache: bool = True,
    ) -> PaginatedProducts:
        key = make_key(query, max_pages, per_page, sort)

        if use_cache:
            hit = await self.cache.get(self.NS_SEARCH, key)
            if hit:
                logger.info("cache hit search query=%r", query)
                model = PaginatedProducts.model_validate(hit)
                model.cached = True
                return model

        logger.info("scraping search query=%r max_pages=%s", query, max_pages)
        result = await self.scraper.search(
            query=query, max_pages=max_pages, per_page=per_page, sort=sort
        )
        if not result.partial:
            await self.cache.set(self.NS_SEARCH, key, result)
        return result

    async def category(
        self, category_id: str, max_pages: int = 5, use_cache: bool = True
    ) -> PaginatedProducts:
        key = make_key(category_id, max_pages)
        if use_cache:
            hit = await self.cache.get(self.NS_CATEGORY, key)
            if hit:
                logger.info("cache hit category=%s", category_id)
                model = PaginatedProducts.model_validate(hit)
                model.cached = True
                return model

        logger.info("scraping category=%s max_pages=%s", category_id, max_pages)
        result = await self.scraper.category(category_id, max_pages=max_pages)
        if not result.partial:
            await self.cache.set(self.NS_CATEGORY, key, result)
        return result

    async def item(self, item_id: str, use_cache: bool = True) -> ItemResponse:
        key = make_key(item_id)
        if use_cache:
            hit = await self.cache.get(self.NS_ITEM, key)
            if hit:
                logger.info("cache hit item=%s", item_id)
                detail = ProductDetail.model_validate(hit)
                return ItemResponse(item=detail, cached=True)

        logger.info("scraping item=%s", item_id)
        detail = await self.scraper.item(item_id)
        await self.cache.set(self.NS_ITEM, key, detail)
        return ItemResponse(item=detail, cached=False)
