from datetime import datetime

from pydantic import BaseModel, Field, HttpUrl


class Price(BaseModel):
    raw: str | None = Field(None, description="Original price string as shown on the page")
    value: float | None = None
    currency: str | None = None


class ProductSummary(BaseModel):
    """A product as it appears in a search/category listing."""

    item_id: str | None = None
    title: str
    url: HttpUrl
    image_url: HttpUrl | None = None
    price: Price = Price()
    shipping: str | None = None
    condition: str | None = None
    seller: str | None = None
    location: str | None = None
    bids: int | None = None
    rating: float | None = None
    rating_count: int | None = None


class ProductDetail(ProductSummary):
    """A product page with extra fields available only on the detail view."""

    description: str | None = None
    specifications: dict[str, str] = Field(default_factory=dict)
    images: list[HttpUrl] = Field(default_factory=list)
    available_quantity: int | None = None
    sold_quantity: int | None = None


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=300)
    max_pages: int = Field(default=5, ge=1, le=20)
    per_page: int | None = Field(default=None, ge=1, le=240)
    sort: str | None = Field(
        default=None,
        description="eBay sort code: e.g. 12 (Best Match), 15 (Ending Soonest), 1 (Newly Listed)",
    )
    use_cache: bool = True


class CategoryRequest(BaseModel):
    category_id: str = Field(min_length=1)
    max_pages: int = Field(default=5, ge=1, le=20)
    use_cache: bool = True


class PaginatedProducts(BaseModel):
    query: str | None = None
    category_id: str | None = None
    items: list[ProductSummary]
    pages_scraped: int
    page_count_estimate: int | None = None
    total_estimate: int | None = None
    partial: bool = Field(
        default=False, description="True when one or more pages failed mid-crawl"
    )
    cached: bool = False
    fetched_at: datetime = Field(default_factory=datetime.utcnow)


class ItemResponse(BaseModel):
    item: ProductDetail
    cached: bool = False
    fetched_at: datetime = Field(default_factory=datetime.utcnow)


class HealthResponse(BaseModel):
    status: str = "ok"
    app: str
    version: str
    environment: str
