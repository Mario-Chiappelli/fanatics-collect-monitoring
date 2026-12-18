"""Indefinite identity mappings and separately replaceable graded snapshots."""

import hashlib
from datetime import datetime

from automation.market import CardIdentity, MarketData
from automation.storage.private import DocumentStore

from .normalize import NAME


def key_for(card: CardIdentity) -> str:
    # Printed set size is optional. Never ignore a conflicting supplied size.
    canonical = card.model_copy(update={"number": card.number.split("/")[0]})
    return hashlib.sha256(canonical.model_dump_json().encode()).hexdigest()


def compatible(wanted: CardIdentity, stored: CardIdentity) -> bool:
    return key_for(wanted) == key_for(stored) and (
        "/" not in wanted.number or wanted.number == stored.number
    )


def market_key(product: str, card: CardIdentity) -> str:
    return f"ppt_{product}_{card.variant.replace(' ', '_')}_psa10"


class TrackerCache:
    def __init__(self, store: DocumentStore, dry_run: bool):
        self.store = store
        self.dry_run = dry_run

    def identity(self, card: CardIdentity) -> str | None:
        with self.store.transaction("identities") as mappings:
            entry = mappings.get(key_for(card))
        if not entry:
            return None
        product = entry["id"]
        if not isinstance(product, str) or not product.isdigit():
            raise ValueError("Invalid mapping")
        return product

    def map(
        self, card: CardIdentity, product: str | None, previous: str | None
    ) -> None:
        if self.dry_run or product == previous:
            return
        key = key_for(card)
        with self.store.transaction("identities") as mappings:
            if mappings.get(key, {}).get("id") != previous:
                return  # Preserve a concurrent correction.
            if product:
                mappings[key] = {"id": product, "card": card.model_dump()}
            else:
                mappings.pop(key, None)

    def read(
        self, card: CardIdentity, product: str, now: datetime
    ) -> MarketData | None:
        with self.store.transaction(market_key(product, card)) as raw:
            if not raw:
                return None
            data = MarketData.model_validate(raw)
        if (
            compatible(card, data.card)
            and data.tcgplayer_id == product
            and data.provider == NAME
            and data.grader == "PSA"
            and data.grade == 10
            and data.retrieved_at <= now
        ):
            return data
        return None

    def save(self, data: MarketData) -> None:
        if not self.dry_run:
            with self.store.transaction(
                market_key(data.tcgplayer_id, data.card)
            ) as raw:
                if (
                    raw
                    and MarketData.model_validate(raw).retrieved_at > data.retrieved_at
                ):
                    return  # An overlapping refresh already saved a newer quote.
                raw.clear()
                raw.update(data.model_dump(mode="json"))
