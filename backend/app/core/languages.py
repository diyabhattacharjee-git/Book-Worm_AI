"""Language names, ISO 639-1 codes and script detection shared by search, the assistant and the catalogue."""

from __future__ import annotations

import re
import unicodedata

# Spoken name -> ISO 639-1 code. Several names may map to one code (bangla/bengali, odia/oriya).
LANGUAGE_CODES: dict[str, str] = {
    "english": "en", "hindi": "hi", "bengali": "bn", "bangla": "bn", "tamil": "ta", "telugu": "te",
    "marathi": "mr", "gujarati": "gu", "kannada": "kn", "malayalam": "ml", "punjabi": "pa", "urdu": "ur",
    "odia": "or", "oriya": "or", "assamese": "as", "sanskrit": "sa", "nepali": "ne", "konkani": "kok",
    "maithili": "mai", "sindhi": "sd", "kashmiri": "ks",
    "spanish": "es", "french": "fr", "german": "de", "italian": "it", "portuguese": "pt", "russian": "ru",
    "japanese": "ja", "chinese": "zh", "korean": "ko", "arabic": "ar", "dutch": "nl",
}

# Code -> display name (first name listed above wins).
LANGUAGE_NAMES: dict[str, str] = {}
for _name, _code in LANGUAGE_CODES.items():
    LANGUAGE_NAMES.setdefault(_code, _name.capitalize())

INDIAN_LANGUAGES = frozenset({"hi", "bn", "ta", "te", "mr", "gu", "kn", "ml", "pa", "ur", "or", "as", "sa", "ne",
                              "kok", "mai", "sd", "ks"})

_NAME_ALT = "|".join(sorted(LANGUAGE_CODES, key=len, reverse=True))
_BOOKISH = r"(?:books?|novels?|literature|fiction|poetry|poems?|stories|short stories|classics?|titles?|writers?|authors?)"
# "in Hindi", "written in Tamil", "translated into Bengali", "Hindi books", "Bengali classics"
LANGUAGE_PHRASE = re.compile(
    rf"\b(?:(?:in|written in|translated (?:in|into)|originally in)\s+(?P<a>{_NAME_ALT})\b"
    rf"|(?P<b>{_NAME_ALT})\s+(?:language\s+)?{_BOOKISH}\b)", re.I)


def language_in_text(text: str) -> str | None:
    """ISO code of a language the text asks for ("Hindi novels", "in Tamil"), else None."""
    m = LANGUAGE_PHRASE.search(text or "")
    if not m:
        return None
    return LANGUAGE_CODES[(m.group("a") or m.group("b")).lower()]


def language_name(code: str | None) -> str:
    return LANGUAGE_NAMES.get((code or "").lower(), (code or "unknown").upper())


# Unicode script (from the character name's first word) -> languages normally written in it.
SCRIPT_LANGUAGES: dict[str, frozenset[str]] = {
    "DEVANAGARI": frozenset({"hi", "mr", "sa", "ne", "kok", "mai"}),
    "BENGALI": frozenset({"bn", "as"}),
    "TAMIL": frozenset({"ta"}),
    "TELUGU": frozenset({"te"}),
    "KANNADA": frozenset({"kn"}),
    "MALAYALAM": frozenset({"ml"}),
    "GUJARATI": frozenset({"gu"}),
    "GURMUKHI": frozenset({"pa"}),
    "ORIYA": frozenset({"or"}),
    "ARABIC": frozenset({"ur", "ar", "sd", "ks"}),
    "LATIN": frozenset(),  # Latin script says nothing: transliterated Indian titles are common
}


def dominant_script(text: str) -> str | None:
    """The script most letters of the text are written in (e.g. "DEVANAGARI", "LATIN"), else None."""
    counts: dict[str, int] = {}
    for ch in text or "":
        if unicodedata.category(ch)[0] != "L":
            continue
        script = unicodedata.name(ch, "").split(" ")[0]
        if script:
            counts[script] = counts.get(script, 0) + 1
    return max(counts, key=counts.__getitem__) if counts else None


def script_matches_language(text: str, code: str | None) -> bool:
    """False only when the text is clearly in a script that the language is never written in.

    Used to reject source records whose language code contradicts the title (a Tamil-script title
    tagged "hi"); Latin titles are always accepted because transliterations are normal."""
    script = dominant_script(text)
    if not code or script is None or script == "LATIN":
        return True
    langs = SCRIPT_LANGUAGES.get(script)
    if langs is None:
        return True
    return code in langs
