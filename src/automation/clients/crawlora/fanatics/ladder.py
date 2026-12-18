"""Shared reference prices for English PSA 10 cards. Never cache auction bids."""

import logging
from datetime import datetime, timedelta
from decimal import Decimal
from hashlib import sha256

from pydantic import AwareDatetime, BaseModel, Field, ValidationError

from automation.clients.pokemon_price_tracker.identity import parse_title
from automation.storage.private import DocumentStore

LOG = logging.getLogger(__name__)
DOCUMENT = "ladder_english_psa10"
TTL = timedelta(hours=24)


class Quote(BaseModel):
    price: Decimal = Field(gt=0, lt=Decimal("1e12"), allow_inf_nan=False)
    observed: AwareDatetime

    def fresh(self, now: datetime) -> bool:
        return timedelta(0) <= now - self.observed < TTL


def card_key(title: str) -> str | None:
    card = parse_title(title)
    if not card or not card.set_name or card.language != "english":
        return None
    # Include the printing and full collector number to avoid ambiguous reuse.
    return sha256(card.model_dump_json().encode()).hexdigest()


class LadderCache:
    """Load once on demand, then merge pending quotes in one private transaction."""

    def __init__(self, store: DocumentStore | None = None, *, dry_run: bool = False):
        self.store = store
        self.dry_run = dry_run
        self.saved: dict[str, Quote] | None = None
        self.pending: dict[str, Quote] = {}

    @staticmethod
    def _valid(rows: dict, now: datetime) -> dict[str, Quote]:
        valid = {}
        for key, value in rows.items():
            try:
                quote = Quote.model_validate(value)
            except ValidationError:
                continue
            if quote.fresh(now):
                valid[key] = quote
        return valid

    def read(self, title: str, now: datetime) -> Decimal | None:
        key = card_key(title)
        if key is None:
            return None
        if self.saved is None:
            self.saved = {}
            if self.store:
                try:
                    with self.store.transaction(DOCUMENT) as rows:
                        self.saved = self._valid(rows, now)
                except Exception as exc:  # noqa: BLE001 - cache failures cannot block a scan
                    LOG.warning(
                        "Card Ladder cache read failed (%s)", type(exc).__name__
                    )
        quote = self.pending.get(key) or self.saved.get(key)
        return quote.price if quote and quote.fresh(now) else None

    def record(self, title: str, price: Decimal | None, observed: datetime) -> None:
        if price is None or not price.is_finite() or not 0 < price < Decimal("1e12"):
            return
        key = card_key(title)
        if key and (key not in self.pending or self.pending[key].observed < observed):
            self.pending[key] = Quote(price=price, observed=observed)

    def flush(self, now: datetime) -> None:
        if not self.store or self.dry_run or not self.pending:
            return
        try:
            with self.store.transaction(DOCUMENT) as rows:
                latest = self._valid(rows, now)
                for key, quote in self.pending.items():
                    if quote.fresh(now) and (
                        key not in latest or latest[key].observed < quote.observed
                    ):
                        latest[key] = quote
                rows.clear()
                rows.update({k: q.model_dump(mode="json") for k, q in latest.items()})
            self.saved = latest
            self.pending.clear()
        except Exception as exc:  # noqa: BLE001 - report still usable without persistence
            LOG.warning("Card Ladder cache write failed (%s)", type(exc).__name__)
