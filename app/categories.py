"""Map each store's categories to ours, using the editable rules in config/categories.toml."""

import tomllib
from dataclasses import dataclass

from app.text import contains_phrase, fold

UNCLASSIFIED = "sin_clasificar"
CATEGORY_LABELS = {
    "audio": "Audio",
    "teclados": "Teclados",
    "mouse": "Mouse",
    "monitores": "Monitores",
    UNCLASSIFIED: "Sin clasificar",
}
_RULE_KEYS = {"category", "store", "store_category", "title_any", "title_none"}


class RulesError(ValueError):
    pass


@dataclass(frozen=True)
class Rule:
    category: str
    store: str | None = None
    store_category: str | None = None  # whole-word phrase inside the store's category
    title_any: tuple[str, ...] = ()  # at least one phrase in the title
    title_none: tuple[str, ...] = ()  # none of these phrases in the title

    def matches(self, store_slug: str, store_category: str, title: str) -> bool:
        if self.store is not None and self.store != store_slug:
            return False
        if self.store_category is not None and not contains_phrase(store_category, self.store_category):
            return False
        if self.title_any and not any(contains_phrase(title, p) for p in self.title_any):
            return False
        if any(contains_phrase(title, p) for p in self.title_none):
            return False
        return True


def classify(rules: list[Rule], store_slug: str, store_category: str | None, title: str) -> str:
    """First matching rule wins; nothing matching means 'sin_clasificar'."""
    folded_category, folded_title = fold(store_category), fold(title)
    for rule in rules:
        if rule.matches(store_slug, folded_category, folded_title):
            return rule.category
    return UNCLASSIFIED


def load_rules(path: str) -> list[Rule]:
    with open(path, "rb") as f:
        return parse_rules(tomllib.load(f))


def parse_rules(data: dict) -> list[Rule]:
    rules = []
    for i, entry in enumerate(data.get("rule", []), start=1):
        unknown = set(entry) - _RULE_KEYS
        if unknown:
            raise RulesError(f"regla {i}: campos desconocidos {sorted(unknown)}")
        category = entry.get("category")
        if category not in CATEGORY_LABELS:
            raise RulesError(f"regla {i}: categoría '{category}' no existe")
        if not ({"store", "store_category", "title_any"} & set(entry)):
            raise RulesError(f"regla {i}: necesita store, store_category o title_any")
        rules.append(
            Rule(
                category=category,
                store=entry.get("store"),
                store_category=entry.get("store_category"),
                title_any=tuple(entry.get("title_any", [])),
                title_none=tuple(entry.get("title_none", [])),
            )
        )
    return rules
