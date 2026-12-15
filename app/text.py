import re
import unicodedata

_NON_ALNUM = re.compile(r"[^a-z0-9]+")


def fold(text: str | None) -> str:
    """Lowercase, strip accents, and turn anything that is not a letter or digit into one space."""
    if not text:
        return ""
    decomposed = unicodedata.normalize("NFKD", text.lower())
    without_accents = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return _NON_ALNUM.sub(" ", without_accents).strip()


def contains_phrase(haystack_folded: str, phrase: str) -> bool:
    """Whole-word match: 'monitor' does not match 'monitoreo'."""
    needle = fold(phrase)
    return bool(needle) and f" {needle} " in f" {haystack_folded} "
