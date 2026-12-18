"""English reference artwork only. Never use catalog matching for valuation."""

from automation.clients.pokemon_price_tracker.identity import parse_title

# English expansion ID, printed size and total including secret cards.
# Mega Evolution uses TCGdex set IDs and three-digit collector numbers.
# https://github.com/PokemonTCG/pokemon-tcg-data/blob/master/sets/en.json
SETS = {
    "battle styles": ("swsh5", 163, 183),
    "chilling reign": ("swsh6", 198, 233),
    "evolving skies": ("swsh7", 203, 237),
    "fusion strike": ("swsh8", 264, 284),
    "brilliant stars": ("swsh9", 172, 186),
    "astral radiance": ("swsh10", 189, 216),
    "lost origin": ("swsh11", 196, 217),
    "silver tempest": ("swsh12", 195, 215),
    "crown zenith": ("swsh12pt5", 159, 160),
    "scarlet and violet": ("sv1", 198, 258),
    "paldea evolved": ("sv2", 193, 279),
    "obsidian flames": ("sv3", 197, 230),
    "151": ("sv3pt5", 165, 207),
    "paradox rift": ("sv4", 182, 266),
    "paldean fates": ("sv4pt5", 91, 245),
    "temporal forces": ("sv5", 162, 218),
    "twilight masquerade": ("sv6", 167, 226),
    "shrouded fable": ("sv6pt5", 64, 99),
    "stellar crown": ("sv7", 142, 175),
    "surging sparks": ("sv8", 191, 252),
    "prismatic evolutions": ("sv8pt5", 131, 180),
    "journey together": ("sv9", 159, 190),
    "destined rivals": ("sv10", 182, 244),
    "black bolt": ("zsv10pt5", 86, 172),
    "white flare": ("rsv10pt5", 86, 173),
    "mega evolution": ("me01", 132, 188),
    "phantasmal flames": ("me02", 94, 130),
    "ascended heroes": ("me02.5", 217, 295),
    "perfect order": ("me03", 88, 124),
    "chaos rising": ("me04", 86, 122),
    "pitch black": ("me05", 84, 120),
}


def catalog_art(title: str) -> str | None:
    card = parse_title(title)
    if not card or card.language != "english" or card.set_name not in SETS:
        return None
    code, printed, total = SETS[card.set_name]
    number, _, denominator = card.number.partition("/")
    if denominator and denominator != str(printed):
        return None
    if not number.isascii() or not number.isdecimal() or not 1 <= int(number) <= total:
        return None
    if code.startswith("me"):
        return f"https://assets.tcgdex.net/en/me/{code}/{int(number):03d}/low.png"
    return f"https://images.pokemontcg.io/{code}/{int(number)}.png"
