from datetime import datetime
from decimal import Decimal

from automation.market import CardIdentity, MarketData

NAME = "Pokémon Price Tracker"


def normalize_grade(row: dict, card: CardIdentity, now: datetime) -> MarketData | None:
    ebay = row.get("ebay") or {}
    grade = (ebay.get("salesByGrade") or {}).get("psa10")
    if not grade:
        return None
    smart = grade.get("smartMarketPrice") or {}
    flags = (
        ebay.get("smartPriceOutlierByGrade")
        or row.get("smartPriceOutlierByGrade")
        or {}
    )
    sources = grade.get("salesBySource") or {}
    data = MarketData(
        provider=NAME,
        tcgplayer_id=str(row["tcgPlayerId"]),
        card=card,
        grader="PSA",
        grade=Decimal(10),
        retrieved_at=now,
        updated_at=grade.get("lastMarketUpdate"),
        last_sale=grade.get("lastSaleDate"),
        count=grade.get("count"),
        average=grade.get("averagePrice"),
        median=grade.get("medianPrice"),
        minimum=grade.get("minPrice"),
        maximum=grade.get("maxPrice"),
        average_7d=grade.get("marketPrice7Day"),
        median_7d=grade.get("marketPriceMedian7Day"),
        daily_volume_7d=grade.get("dailyVolume7Day"),
        trend=grade.get("marketTrend"),
        smart_price=smart.get("price"),
        confidence=smart.get("confidence"),
        method=smart.get("method"),
        window_days=smart.get("daysUsed"),
        outlier=flags.get(
            "psa10", grade.get("smartPriceOutlier", smart.get("isOutlier"))
        ),
        sources={
            k: sources[k] for k in ("ebay", "fanatics") if sources.get(k) is not None
        }
        or None,
    )
    if all(
        value is None
        for value in (
            data.count,
            data.average,
            data.median,
            data.minimum,
            data.maximum,
            data.average_7d,
            data.median_7d,
            data.daily_volume_7d,
            data.smart_price,
            data.last_sale,
            data.sources,
        )
    ):
        return None
    return data
