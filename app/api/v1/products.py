from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.deps import get_ebay_service
from app.core.exceptions import BlockedError, FetchError, NotFoundError, ParseError
from app.schemas.product import ItemResponse, PaginatedProducts
from app.services.ebay_service import EbayService

router = APIRouter(prefix="/products", tags=["products"])


def _wrap_scraper_errors(exc: Exception) -> HTTPException:
    if isinstance(exc, NotFoundError):
        return HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc))
    if isinstance(exc, BlockedError):
        return HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))
    if isinstance(exc, FetchError):
        return HTTPException(status.HTTP_502_BAD_GATEWAY, detail=str(exc))
    if isinstance(exc, ParseError):
        return HTTPException(status.HTTP_502_BAD_GATEWAY, detail=str(exc))
    return HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc))


@router.get("/search", response_model=PaginatedProducts)
async def search_products(
    q: str = Query(..., min_length=1, max_length=300, description="Search query"),
    max_pages: int = Query(5, ge=1, le=20),
    per_page: int | None = Query(None, ge=1, le=240),
    sort: str | None = Query(None, description="eBay sort code, e.g. 12, 15, 1"),
    use_cache: bool = Query(True),
    service: EbayService = Depends(get_ebay_service),
) -> PaginatedProducts:
    try:
        return await service.search(
            query=q,
            max_pages=max_pages,
            per_page=per_page,
            sort=sort,
            use_cache=use_cache,
        )
    except (NotFoundError, BlockedError, FetchError, ParseError) as exc:
        raise _wrap_scraper_errors(exc) from exc


@router.get("/category/{category_id}", response_model=PaginatedProducts)
async def browse_category(
    category_id: str,
    max_pages: int = Query(5, ge=1, le=20),
    use_cache: bool = Query(True),
    service: EbayService = Depends(get_ebay_service),
) -> PaginatedProducts:
    try:
        return await service.category(
            category_id=category_id, max_pages=max_pages, use_cache=use_cache
        )
    except (NotFoundError, BlockedError, FetchError, ParseError) as exc:
        raise _wrap_scraper_errors(exc) from exc


@router.get("/{item_id}", response_model=ItemResponse)
async def get_item(
    item_id: str,
    use_cache: bool = Query(True),
    service: EbayService = Depends(get_ebay_service),
) -> ItemResponse:
    try:
        return await service.item(item_id=item_id, use_cache=use_cache)
    except (NotFoundError, BlockedError, FetchError, ParseError) as exc:
        raise _wrap_scraper_errors(exc) from exc
