"""Decide when listings from different stores are the same product.

Rule: same brand AND same model code. To stay on the safe side we also require the
same colour and the same condition (new vs refurbished). When anything is missing
or ambiguous there is no key, and the listing stays on its own.
"""

import re
import unicodedata

from app.text import contains_phrase, fold

REFURBISHED_WORDS = (
    "seminuevo", "semi nuevo", "reacondicionado", "refurbished", "outlet",
    "openbox", "open box", "usado", "caja abierta",
)

COLORS = {
    "negro": "negro", "black": "negro",
    "blanco": "blanco", "white": "blanco",
    "azul": "azul", "blue": "azul",
    "rojo": "rojo", "red": "rojo",
    "rosado": "rosado", "rosa": "rosado", "pink": "rosado",
    "gris": "gris", "grey": "gris", "gray": "gris", "grafito": "gris", "graphite": "gris",
    "verde": "verde", "green": "verde",
    "morado": "morado", "purpura": "morado", "purple": "morado", "lila": "morado", "violeta": "morado",
    "amarillo": "amarillo", "yellow": "amarillo",
    "naranjo": "naranjo", "naranja": "naranjo", "orange": "naranjo",
    "plateado": "plateado", "silver": "plateado",
    "dorado": "dorado", "gold": "dorado",
    "beige": "beige", "celeste": "celeste", "cafe": "cafe", "brown": "cafe",
}

# Words that change the model when they follow the code: "G502 X" is not "G502 HERO".
MODEL_SUFFIXES = {
    "PLUS", "PRO", "MAX", "MINI", "LITE", "ULTRA", "SE", "X", "S", "AIR", "NEO",
    "HERO", "LIGHTSPEED", "WIRELESS", "TKL",
}

_TOKEN_SPLIT = re.compile(r"[\s/,;()+|\[\]]+")
_KEEP = re.compile(r"[^A-Z0-9]")
# Specifications that look like codes but are not models: 7200DPI, 144HZ, 2K, 65W, BT5.3 ...
_SPEC = re.compile(
    r"^\d+(K|HZ|MS|DPI|W|WATTS|MAH|GB|TB|MB|MM|CM|M|H|HRS|HR|P|V|GHZ|MHZ|DB|IN|PULG|X|MP|FPS|G)$"
    r"|^(BT|IPX|IP|USB|WIFI|HDMI|PD|QC|DDR|GEN|PCIE|AX|AC|IPS|FHD|QHD|UHD|RGB|LED)\d"
    r"|^\d+X\d+$"
)


def brand_key(brand: str | None) -> str | None:
    key = fold(brand).replace(" ", "")
    return key or None


def condition(title: str) -> str:
    folded = fold(title)
    return "reacondicionado" if any(contains_phrase(folded, w) for w in REFURBISHED_WORDS) else "nuevo"


def colors(title: str) -> tuple[str, ...]:
    words = fold(title).split()
    return tuple(sorted({COLORS[w] for w in words if w in COLORS}))


def model_key(title: str, brand: str | None = None) -> str | None:
    """The model code(s) found in the title, or None when there is none."""
    upper = _strip_accents(title).upper()
    tokens = [t for t in _TOKEN_SPLIT.split(upper) if t]
    brand_folded = brand_key(brand)
    codes = []
    for i, token in enumerate(tokens):
        code = _KEEP.sub("", token)
        if not _is_model_code(code) or (brand_folded and code.lower() == brand_folded):
            continue
        suffix = ""
        for following in tokens[i + 1 :]:
            word = _KEEP.sub("", following)
            if word not in MODEL_SUFFIXES:
                break
            suffix += word
        codes.append(code + suffix)
    if not codes:
        return None
    return "+".join(sorted(set(codes)))


def group_key(title: str, brand: str | None) -> str | None:
    """Same key means same product. None means 'keep it on its own'."""
    b = brand_key(brand)
    m = model_key(title, brand)
    if b is None or m is None:
        return None
    return f"{b}|{m}|{'-'.join(colors(title))}|{condition(title)}"


def _is_model_code(code: str) -> bool:
    return (
        3 <= len(code) <= 20
        and any(c.isalpha() for c in code)
        and any(c.isdigit() for c in code)
        and not _SPEC.match(code)
    )


def _strip_accents(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))
