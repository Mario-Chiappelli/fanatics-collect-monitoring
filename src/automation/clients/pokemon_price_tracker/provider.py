import logging
import time
from datetime import datetime, timedelta

from automation.market import CardIdentity, MarketData, MarketResult
from automation.storage.private import DocumentStore

from .cache import TrackerCache, compatible, key_for
from .client import TrackerClient
from .config import TrackerConfig
from .identity import number, parse_title, resolve, search_query
from .normalize import NAME, normalize_grade

LOG = logging.getLogger(__name__)


class UnavailableTracker:
    name = NAME

    def lookup(self, title: str, now: datetime) -> MarketResult:
        return MarketResult(provider=NAME)


class TrackerProvider:
    name = NAME

    def __init__(
        self,
        client: TrackerClient,
        store: DocumentStore,
        config: TrackerConfig,
        dry_run: bool,
    ):
        self.client = client
        self.cache = TrackerCache(store, dry_run)
        self.ttl = timedelta(hours=config.market_data_cache_ttl_hours)
        self.limit = config.search_result_limit
        self.remaining_lookups: int | None = None
        self.cache_hits = self.cache_misses = self.duplicates = 0
        self.matched = self.unmatched = 0
        self.seen: dict[str, MarketResult] = {}

    def lookup(
        self, title: str, now: datetime, *, cache_only: bool = False
    ) -> MarketResult:
        card = parse_title(title)
        if not card:
            self.unmatched += 1
            LOG.info("ppt event=match status=unsupported")
            return MarketResult(provider=NAME)
        key = key_for(card)
        previous = self.seen.get(key)
        if previous and (previous.data is None or compatible(card, previous.data.card)):
            self.duplicates += 1
            LOG.info("ppt event=cache status=duplicate")
            return previous
        before = self.matched
        result = self._lookup(card, now, cache_only)
        if before == self.matched:
            self.unmatched += 1
        if not cache_only or result.data:
            self.seen[key] = result
        return result

    def _lookup(
        self, card: CardIdentity, now: datetime, cache_only: bool
    ) -> MarketResult:
        start = time.monotonic()
        cached = None
        try:
            product = self.cache.identity(card)
            if product:
                cached = self.cache.read(card, product, now)
            if cached:
                self.cache_hits += 1
                age = now - cached.retrieved_at
                LOG.info(
                    "ppt event=cache status=hit age_seconds=%d", age.total_seconds()
                )
                if age < self.ttl:
                    self.matched += 1
                    return self._result(cached, now)
            else:
                self.cache_misses += 1
                LOG.info("ppt event=cache status=miss mapped=%s", bool(product))

            if cache_only or self.remaining_lookups == 0:
                return MarketResult(
                    provider=NAME, data=cached, stale=cached is not None
                )
            if self.remaining_lookups is not None:
                self.remaining_lookups -= 1
            search = search_query(card)
            rows, more = self.client.cards(search, product)
            if more and not product and self.limit > 1:
                rows, more = self.client.cards(search, None, self.limit)
            row = None if more else resolve(card, rows, product)
            if row is None:
                LOG.info("ppt event=match status=unverified")
                self.cache.map(card, None, product)
                return MarketResult(provider=NAME)
            self.matched += 1
            LOG.info("ppt event=match status=verified")
            if "/" in str(row["cardNumber"]):
                card = card.model_copy(
                    update={"number": number(str(row["cardNumber"]))}
                )
            self.cache.map(card, str(row["tcgPlayerId"]), product)
            data = normalize_grade(row, card, self.client.clock())
            if data is None:
                LOG.info("ppt event=grade status=missing")
                return MarketResult(provider=NAME)
            self.cache.save(data)
            return self._result(data, data.retrieved_at)
        except Exception as exc:  # noqa: BLE001 - optional cache or provider failure
            # Validation and transport messages can contain private data.
            LOG.warning(
                "ppt event=unavailable reason=%s stale=%s",
                type(exc).__name__,
                bool(cached),
            )
            return MarketResult(provider=NAME, data=cached, stale=cached is not None)
        finally:
            LOG.info("ppt event=lookup seconds=%.3f", time.monotonic() - start)

    def _result(self, data: MarketData, now: datetime) -> MarketResult:
        stale = data.updated_at is not None and (
            data.updated_at > now or now - data.updated_at >= self.ttl
        )
        return MarketResult(provider=NAME, data=data, stale=stale)
