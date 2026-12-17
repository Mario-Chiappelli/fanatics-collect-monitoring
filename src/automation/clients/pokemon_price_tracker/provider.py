import logging
import time
from datetime import datetime, timedelta

from automation.market import CardIdentity, MarketData, MarketResult
from automation.storage.private import DocumentStore

from .cache import TrackerCache, compatible, key_for
from .client import TrackerClient
from .config import TrackerConfig
from .identity import number, parse_title, resolve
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
        self.seen: dict[str, MarketResult] = {}

    def lookup(self, title: str, now: datetime) -> MarketResult:
        card = parse_title(title)
        if not card:
            LOG.info("ppt event=match status=unsupported")
            return MarketResult(provider=NAME)
        key = key_for(card)
        previous = self.seen.get(key)
        if previous and (previous.data is None or compatible(card, previous.data.card)):
            LOG.info("ppt event=cache status=duplicate")
            return previous
        result = self._lookup(card, now)
        self.seen[key] = result
        return result

    def _lookup(self, card: CardIdentity, now: datetime) -> MarketResult:
        start = time.monotonic()
        cached = None
        try:
            product = self.cache.identity(card)
            if product:
                cached = self.cache.read(card, product, now)
            if cached:
                age = now - cached.retrieved_at
                LOG.info(
                    "ppt event=cache status=hit age_seconds=%d", age.total_seconds()
                )
                if age < self.ttl:
                    return self._result(cached, now)
            else:
                LOG.info("ppt event=cache status=miss mapped=%s", bool(product))

            search = f"{card.name.title()} {card.number.split('/')[0]} {card.set_name.title()}"
            rows, more = self.client.cards(search, product)
            if more and not product and self.limit > 1:
                rows, more = self.client.cards(search, None, self.limit)
            row = None if more else resolve(card, rows, product)
            if row is None:
                LOG.info("ppt event=match status=unverified")
                self.cache.map(card, None, product)
                return MarketResult(provider=NAME)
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
        stale = data.updated_at is not None and now - data.updated_at >= self.ttl
        return MarketResult(provider=NAME, data=data, stale=stale)
