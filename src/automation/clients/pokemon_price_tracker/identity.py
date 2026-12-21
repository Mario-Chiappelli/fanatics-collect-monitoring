"""Build compact English searches and verify the returned card identity."""

import re
import unicodedata

from automation.market import CardIdentity

VARIANTS = {
    "ir": "illustration rare",
    "sir": "special illustration rare",
    "sar": "special art rare",
    "full art": "full art",
    "alt art": "alternate art",
    "alternative art": "alternate art",
    "double rare": "double rare",
    "ultra rare": "ultra rare",
    "reverse holo": "reverse holofoil",
    "holo": "holofoil",
}
VARIANT = "|".join(
    sorted(set(VARIANTS) | set(VARIANTS.values()), key=len, reverse=True)
)
# Packaging describes how a promo was distributed, not its numbered set.
MEGA_PROMO = "mega evolution promo"
PROMO_PREFIX = re.compile(
    r"^mega (?:evolution )?promo(?:s)?"
    r"(?: first partner illustration (?:s\d+|series \d+)| box)?(?= |$)"
)
NUMBER = r"[a-z]{0,4}\d+[a-z]?(?:/[a-z]{0,4}\d+)?"
TITLE = re.compile(
    rf"(?P<before>.+?)\s+#(?P<number>{NUMBER})(?:\s+(?P<after>.+?))?"
    r"\s+psa\s+10(?:\.0)?(?:\s+gem(?:\s+mint|\s+mt)?)?",
    re.IGNORECASE,
)


def normalize(value: str) -> str:
    text = unicodedata.normalize("NFKD", value.casefold()).replace("&", " and ")
    text = "".join(c for c in text if not unicodedata.combining(c))
    return " ".join(
        re.sub(r"[^\w♀♂]+", " ", text.replace("’", "").replace("'", "")).split()
    )


def number(value: str) -> str:
    return re.sub(r"(?<!\d)0+(?=\d)", "", value.strip().lower().lstrip("#"))


def set_name(value: str) -> str:
    text = normalize(
        re.sub(
            r"^(?:me|sv|swsh|sm|xy)(?:\d+[a-z]*)?\s*:\s*",
            "",
            value,
            flags=re.IGNORECASE,
        )
    )
    if PROMO_PREFIX.fullmatch(text):
        return MEGA_PROMO
    return re.sub(r"^(?:mega evolution|scarlet and violet|sword and shield) ", "", text)


def parse_title(title: str) -> CardIdentity | None:
    match = TITLE.fullmatch(title.strip())
    if not match:
        return None
    before = normalize(match["before"])
    if not re.match(r"^(?:\d{4} )?pokemon ", before):
        return None
    before = re.sub(r"^(?:\d{4} )?pokemon (?:english )?", "", before)
    if re.search(
        r"\b(japanese|jpn|korean|chinese|german|french|spanish|italian)\b", before
    ):
        return None
    promo = PROMO_PREFIX.match(before)
    if promo:
        before = MEGA_PROMO + before[promo.end() :]
    if match["after"]:
        parts = re.fullmatch(rf"(.+?) ({VARIANT})", normalize(match["after"]))
        expansion = before
        name, variant = (
            parts.groups() if parts else (normalize(match["after"]), "unspecified")
        )
    else:
        parts = re.fullmatch(rf"(.+?) ({VARIANT}) (.+)", before)
        if parts:
            expansion, variant, name = parts.groups()
        elif promo:
            expansion, variant = MEGA_PROMO, "unspecified"
            name = before.removeprefix(MEGA_PROMO).strip()
        else:
            # No rarity delimiter. Verify the combined text against the
            # provider's set and name instead of guessing where to split.
            expansion, variant, name = "", "unspecified", before
    if not name or (not expansion and " " not in name):
        return None
    return CardIdentity(
        name=name,
        set_name=set_name(expansion),
        number=number(match["number"]),
        language="english",
        variant=VARIANTS.get(variant, variant),
    )


def search_query(card: CardIdentity) -> str:
    text = f"{card.set_name} {card.name}" if card.set_name else set_name(card.name)
    return f"{text.title()} #{card.number.split('/')[0].upper()}"


def matches(card: CardIdentity, row: dict) -> bool:
    if normalize(row.get("language") or "english") not in {"english", "en"}:
        return False
    expansion = set_name(row.get("setName") or "")
    if not expansion or (card.set_name and expansion != card.set_name):
        return False
    name = row.get("name") or ""
    suffix = re.search(rf"\s+-\s+#?({NUMBER})$", name, re.IGNORECASE)
    numbers = [number(str(row.get("cardNumber") or "")), card.number]
    if suffix:
        numbers.append(number(suffix[1]))
        name = name[: suffix.start()]
    name = normalize(name)
    if not name:
        return False
    if card.set_name:
        if name != card.name:
            return False
    elif f"{expansion} {name}" not in {card.name, set_name(card.name)}:
        return False
    if len({n.split("/")[0] for n in numbers}) != 1:
        return False
    if len({n for n in numbers if "/" in n}) > 1:
        return False
    rarity = normalize(row.get("rarity") or "")
    printing = normalize(
        row.get("printing") or (row.get("prices") or {}).get("primaryPrinting") or ""
    )
    available = {normalize(v) for v in row.get("printingsAvailable") or []}
    available.update(normalize(v) for v in row.get("variants") or {})
    if len(available) > 1 or (printing and available and printing not in available):
        return False  # Graded aggregates are per product, not per printing.
    printing = printing or next(iter(available), "")
    if card.variant == "unspecified":
        return printing in {"holofoil", "normal"}
    if card.variant in {"reverse holofoil", "holofoil"}:
        return printing == card.variant
    if printing not in {"", "holofoil", "normal"}:
        return False
    # Fanatics describes the artwork. The catalog classifies the rarity.
    if card.variant == "full art":
        if card.set_name == MEGA_PROMO:
            return rarity in {"promo", "full art"}
        return rarity in {"ultra rare", "full art"}
    return VARIANTS.get(rarity, rarity) == card.variant


def resolve(card: CardIdentity, rows: list[dict], expected: str | None) -> dict | None:
    candidates = [row for row in rows if matches(card, row)]
    if len(candidates) != 1:
        return None
    row = candidates[0]
    product = str(row.get("tcgPlayerId"))
    if not re.fullmatch(r"[1-9]\d*", product) or (expected and product != expected):
        return None
    return row
