"""Multilingual number grammar parser (Hindi implemented 0-1000 + colloquial; Kannada TODO)."""

import re
from dataclasses import dataclass

DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")


@dataclass(frozen=True)
class NumberParse:
    """Ranked number parse extracted from spoken/typed text."""

    value: float
    confidence: float
    matched_text: str


# Hindi words 0..100 (Latin colloquial transliterations + common Devanagari forms)
_HI_UNITS: dict[str, int] = {
    "shunya": 0,
    "zero": 0,
    "शून्य": 0,
    "ek": 1,
    "एक": 1,
    "do": 2,
    "दो": 2,
    "teen": 3,
    "tin": 3,
    "तीन": 3,
    "chaar": 4,
    "char": 4,
    "चार": 4,
    "paanch": 5,
    "panch": 5,
    "पांच": 5,
    "पाँच": 5,
    "chhah": 6,
    "chhe": 6,
    "che": 6,
    "छह": 6,
    "saat": 7,
    "sat": 7,
    "सात": 7,
    "aath": 8,
    "ath": 8,
    "आठ": 8,
    "nau": 9,
    "no": 9,
    "नौ": 9,
    "das": 10,
    "दस": 10,
    "gyarah": 11,
    "gyaarah": 11,
    "ग्यारह": 11,
    "barah": 12,
    "baarah": 12,
    "बारह": 12,
    "terah": 13,
    "तेरह": 13,
    "chaudah": 14,
    "चौदह": 14,
    "pandrah": 15,
    "पंद्रह": 15,
    "solah": 16,
    "सोलह": 16,
    "satrah": 17,
    "सत्रह": 17,
    "atharah": 18,
    "athaarah": 18,
    "अठारह": 18,
    "unnees": 19,
    "unnis": 19,
    "उन्नीस": 19,
    "bees": 20,
    "bis": 20,
    "बीस": 20,
    "ikkees": 21,
    "ikkis": 21,
    "बाइस": 22,
    "baaees": 22,
    "bais": 22,
    "teees": 23,
    "teis": 23,
    "chaubees": 24,
    "chaubis": 24,
    "pachchees": 25,
    "pachees": 25,
    "pachis": 25,
    "पच्चीस": 25,
    "chhabbees": 26,
    "chhabbis": 26,
    "sattaees": 27,
    "sattais": 27,
    "atthaees": 28,
    "atthais": 28,
    "untees": 29,
    "untis": 29,
    "tees": 30,
    "tis": 30,
    "तीस": 30,
    "ikattees": 31,
    "battees": 32,
    "taintees": 33,
    "chautees": 34,
    "paintees": 35,
    "paintis": 35,
    "chhattees": 36,
    "saintees": 37,
    "adtees": 38,
    "untaalees": 39,
    "chaalis": 40,
    "chalis": 40,
    "चालीस": 40,
    "iktaalis": 41,
    "bayaalis": 42,
    "taintaalis": 43,
    "chavaalis": 44,
    "paintaalis": 45,
    "paitalis": 45,
    "chhiyaalis": 46,
    "saintaalis": 47,
    "adtaalis": 48,
    "unchaas": 49,
    "pachaas": 50,
    "pachas": 50,
    "पचास": 50,
    "ikyaavan": 51,
    "baavan": 52,
    "tirpan": 53,
    "chauvan": 54,
    "pachpan": 55,
    "chhappan": 56,
    "sattaavan": 57,
    "atthaavan": 58,
    "unsath": 59,
    "saath": 60,
    "sath": 60,
    "साठ": 60,
    "iksath": 61,
    "baasath": 62,
    "tirsath": 63,
    "chausath": 64,
    "painsath": 65,
    "chhiyaasath": 66,
    "sadsath": 67,
    "adsath": 68,
    "unhattar": 69,
    "sattar": 70,
    "सत्तर": 70,
    "ikhattar": 71,
    "bahattar": 72,
    "tihattar": 73,
    "chauhattar": 74,
    "pachhattar": 75,
    "chhihattar": 76,
    "satahattar": 77,
    "athhattar": 78,
    "unaasi": 79,
    "unnasi": 79,
    "assi": 80,
    "assee": 80,
    "अस्सी": 80,
    "ikyaasi": 81,
    "bayaasi": 82,
    "tiraasi": 83,
    "chauraasi": 84,
    "pachaasi": 85,
    "chhiyaasi": 86,
    "sataasi": 87,
    "athaasi": 88,
    "navaasi": 89,
    "nabbe": 90,
    "नब्बे": 90,
    "ikyaanve": 91,
    "baanve": 92,
    "tiraanve": 93,
    "chauraanve": 94,
    "pachaanve": 95,
    "chhiyaanve": 96,
    "sataanve": 97,
    "athaanve": 98,
    "ninyaanve": 99,
    "ninyanve": 99,
}

_HI_MULTIPLIERS: dict[str, int] = {
    "sau": 100,
    "so": 100,
    "सौ": 100,
    "hazaar": 1000,
    "hazar": 1000,
    "हज़ार": 1000,
    "हजार": 1000,
}

_HI_FRACTIONS: dict[str, float] = {
    "dedh": 1.5,
    "डेढ़": 1.5,
    "dhai": 2.5,
    "dhaai": 2.5,
    "ढाई": 2.5,
}


def _parse_hindi_tokens(tokens: list[str]) -> list[NumberParse]:
    parses: list[NumberParse] = []
    n = len(tokens)
    i = 0

    while i < n:
        tok = tokens[i]

        # Numeric digit token
        if re.fullmatch(r"\d+(?:\.\d+)?", tok):
            val = float(tok)
            if i + 1 < n and tokens[i + 1] in _HI_MULTIPLIERS:
                mult = _HI_MULTIPLIERS[tokens[i + 1]]
                parses.append(
                    NumberParse(
                        value=val * mult,
                        confidence=0.98,
                        matched_text=f"{tok} {tokens[i + 1]}",
                    )
                )
                i += 2
                continue
            parses.append(NumberParse(value=val, confidence=0.99, matched_text=tok))
            i += 1
            continue

        # dedh / dhai (1.5, 2.5, dedh sau = 150, dhai sau = 250, dedh hazaar = 1500)
        if tok in _HI_FRACTIONS:
            base = _HI_FRACTIONS[tok]
            if i + 1 < n and tokens[i + 1] in _HI_MULTIPLIERS:
                mult = _HI_MULTIPLIERS[tokens[i + 1]]
                parses.append(
                    NumberParse(
                        value=base * mult,
                        confidence=0.95,
                        matched_text=f"{tok} {tokens[i + 1]}",
                    )
                )
                i += 2
                continue
            parses.append(NumberParse(value=base, confidence=0.95, matched_text=tok))
            i += 1
            continue

        # saadhe (+0.5): e.g., saadhe teen = 3.5, saadhe chaar sau = 450
        if tok in ("saadhe", "sadhe", "साढ़े") and i + 1 < n and tokens[i + 1] in _HI_UNITS:
            base = float(_HI_UNITS[tokens[i + 1]]) + 0.5
            if i + 2 < n and tokens[i + 2] in _HI_MULTIPLIERS:
                mult = _HI_MULTIPLIERS[tokens[i + 2]]
                parses.append(
                    NumberParse(
                        value=base * mult,
                        confidence=0.95,
                        matched_text=f"{tok} {tokens[i + 1]} {tokens[i + 2]}",
                    )
                )
                i += 3
                continue
            parses.append(
                NumberParse(value=base, confidence=0.95, matched_text=f"{tok} {tokens[i + 1]}")
            )
            i += 2
            continue

        # sava (+0.25): sava sau = 125, sava do = 2.25
        if tok in ("sava", "sawa", "सवा"):
            if i + 1 < n and tokens[i + 1] in _HI_MULTIPLIERS:
                mult = _HI_MULTIPLIERS[tokens[i + 1]]
                parses.append(
                    NumberParse(
                        value=1.25 * mult,
                        confidence=0.93,
                        matched_text=f"{tok} {tokens[i + 1]}",
                    )
                )
                i += 2
                continue
            if i + 1 < n and tokens[i + 1] in _HI_UNITS:
                base = float(_HI_UNITS[tokens[i + 1]]) + 0.25
                if i + 2 < n and tokens[i + 2] in _HI_MULTIPLIERS:
                    mult = _HI_MULTIPLIERS[tokens[i + 2]]
                    parses.append(
                        NumberParse(
                            value=base * mult,
                            confidence=0.93,
                            matched_text=f"{tok} {tokens[i + 1]} {tokens[i + 2]}",
                        )
                    )
                    i += 3
                    continue
                parses.append(
                    NumberParse(
                        value=base,
                        confidence=0.93,
                        matched_text=f"{tok} {tokens[i + 1]}",
                    )
                )
                i += 2
                continue

        # paune (-0.25): paune sau = 75, paune do = 1.75
        if tok in ("paune", "पौने"):
            if i + 1 < n and tokens[i + 1] in _HI_MULTIPLIERS:
                mult = _HI_MULTIPLIERS[tokens[i + 1]]
                parses.append(
                    NumberParse(
                        value=0.75 * mult,
                        confidence=0.93,
                        matched_text=f"{tok} {tokens[i + 1]}",
                    )
                )
                i += 2
                continue
            if i + 1 < n and tokens[i + 1] in _HI_UNITS:
                base = float(_HI_UNITS[tokens[i + 1]]) - 0.25
                parses.append(
                    NumberParse(
                        value=base,
                        confidence=0.93,
                        matched_text=f"{tok} {tokens[i + 1]}",
                    )
                )
                i += 2
                continue

        # Standard unit / compound hundred (e.g., "paanch sau pachees" = 525, "ek hazaar" = 1000)
        if tok in _HI_UNITS:
            val = _HI_UNITS[tok]
            consumed = 1
            matched = [tok]
            if i + 1 < n and tokens[i + 1] in _HI_MULTIPLIERS:
                mult = _HI_MULTIPLIERS[tokens[i + 1]]
                val *= mult
                matched.append(tokens[i + 1])
                consumed = 2
                if mult == 100 and i + 2 < n and tokens[i + 2] in _HI_UNITS:
                    val += _HI_UNITS[tokens[i + 2]]
                    matched.append(tokens[i + 2])
                    consumed = 3
            parses.append(
                NumberParse(
                    value=float(val),
                    confidence=0.92,
                    matched_text=" ".join(matched),
                )
            )
            i += consumed
            continue

        # Standalone "sau" (100) or "hazaar" (1000)
        if tok in _HI_MULTIPLIERS:
            mult = _HI_MULTIPLIERS[tok]
            val = mult
            consumed = 1
            matched = [tok]
            if mult == 100 and i + 1 < n and tokens[i + 1] in _HI_UNITS:
                val += _HI_UNITS[tokens[i + 1]]
                matched.append(tokens[i + 1])
                consumed = 2
            parses.append(
                NumberParse(value=float(val), confidence=0.90, matched_text=" ".join(matched))
            )
            i += consumed
            continue

        i += 1

    parses.sort(key=lambda p: p.confidence, reverse=True)
    return parses


def parse_numbers(text: str, lang: str = "hi") -> list[NumberParse]:
    """Parse spoken/written numbers from text into ranked NumberParse results."""
    normalized_lang = lang.lower().split("-")[0]
    if normalized_lang == "kn":
        # TODO: Implement Kannada (0-1000, ondhu, eradu, mooru, etc.) number grammar.
        raise NotImplementedError("Kannada number grammar is a TODO")

    cleaned = text.translate(DEVANAGARI_DIGITS).lower()
    tokens = [t for t in re.split(r"[\s,;!?]+", cleaned) if t]
    if normalized_lang in ("hi", "en"):
        return _parse_hindi_tokens(tokens)

    # Fallback numeric extraction for any other language code
    return [
        NumberParse(value=float(m.group(0)), confidence=0.9, matched_text=m.group(0))
        for m in re.finditer(r"\d+(?:\.\d+)?", cleaned)
    ]
