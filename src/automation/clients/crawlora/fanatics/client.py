import re
from dataclasses import dataclass
from typing import Any

from automation.clients.crawlora.client import CrawloraClient
from automation.core.exceptions import CrawloraError

from .auctions import WeeklyDetail, WeeklyPage
from .models import Listing, ListingDetail, SearchResponse
from .queries import SearchQuery


@dataclass(frozen=True)
class SearchBatch:
    listings: tuple[Listing, ...]
    pages_fetched: int
    reported_total: int
    complete: bool


class FanaticsClient:
    def __init__(self, client: CrawloraClient):
        self.client = client

    def search(self, query: SearchQuery) -> SearchResponse:
        data = self.client.get("fanaticscollect/search", query.to_params())
        response = (
            WeeklyPage.parse_page(data)
            if query.marketplace == "WEEKLY"
            else SearchResponse.model_validate(data)
        )
        if response.page != query.page:
            raise CrawloraError("Search returned an unexpected page number")
        return response

    def collect(self, query: SearchQuery, max_pages: int = 1) -> SearchBatch:
        """Bounded pagination; deduplicate IDs and flag incomplete search coverage."""
        if max_pages < 1:
            raise ValueError("max_pages must be positive")
        seen: dict[str, Listing] = {}
        total = 0
        complete = False
        pages = 0
        for page in range(query.page, query.page + max_pages):
            # Provider documents an approximate 2,400-result ceiling.
            if (page - 1) * query.per_page >= 2400:
                break
            result = self.search(query.model_copy(update={"page": page}))
            pages += 1
            if pages == 1:
                total = result.total
            for item in result.results:
                seen.setdefault(item.id, item)
            if not result.results:
                complete = page == 1 and result.total == 0
                break
            if page >= result.total_pages:
                complete = query.page == 1 and len(seen) >= total
                break

        return SearchBatch(tuple(seen.values()), pages, total, complete)

    def get_categories(self) -> dict[str, Any]:
        return self.client.get("fanaticscollect/categories")

    def get_listing(self, listing_id: str) -> ListingDetail:
        if not re.fullmatch(r"[A-Za-z0-9_-]+", listing_id):
            raise CrawloraError("Invalid listing ID")
        data = self.client.get(
            f"fanaticscollect/listing/{listing_id}",
            {"type": "FIXED"},
            retry_rate_limit=False,
            listing_detail=True,
        )
        detail = ListingDetail.model_validate(data)
        if detail.id != listing_id:
            raise CrawloraError("Unexpected listing ID")
        return detail

    def auctions(self) -> list[dict]:
        rows = self.client.get("fanaticscollect/auctions").get("auctions")
        if not isinstance(rows, list):
            raise CrawloraError("Missing auctions")
        return rows

    def weekly_detail(self, listing_id: str) -> WeeklyDetail:
        if not re.fullmatch(r"[A-Za-z0-9_-]+", listing_id):
            raise CrawloraError("Invalid listing ID")
        data = self.client.get(
            f"fanaticscollect/listing/{listing_id}",
            {"type": "WEEKLY"},
            retry_rate_limit=False,
            listing_detail=True,
        )
        detail = WeeklyDetail.model_validate(data)
        if detail.id != listing_id:
            raise CrawloraError("Unexpected weekly listing ID")
        return detail
