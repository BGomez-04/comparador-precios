from pathlib import Path

import pytest

from app.categories import UNCLASSIFIED, Rule, RulesError, classify, load_rules, parse_rules
from app.text import contains_phrase, fold

RULES = load_rules(str(Path(__file__).parent.parent / "config" / "categories.toml"))


def test_fold_and_whole_word_match():
    assert fold("  AUDÍFONOS Inalámbricos!  ") == "audifonos inalambricos"
    assert contains_phrase(fold("Audífonos de monitoreo"), "monitoreo")
    assert not contains_phrase(fold("Audífonos de monitoreo"), "monitor")
    assert contains_phrase(fold("KIT TECLADO + MOUSE"), "teclado mouse")


@pytest.mark.parametrize(
    "store, store_category, title, expected",
    [
        # Real titles from the stores
        ("casaroyal", "/Entretención/Gamer/Mouse y Teclados/", "REDRAGON MOUSE GAMER GRIFFIN M607 BLACK RGB 7200 DPI ALAMBRICO", "mouse"),
        ("casaroyal", "/Computación/Accesorios y Periféricos/Mouse y Presentadores/", "KENSINGTON COMBO TECLADO + MOUSE ERGONOMICO INALAMBRICO PRO FIT BLACK", "teclados"),
        ("casaroyal", "/Computación/Accesorios y Periféricos/Mouse y Presentadores/", "LOGITECH PRESENTADOR INALAMBRICO", UNCLASSIFIED),
        ("casaroyal", "/Computación/Accesorios y Periféricos/", "LOGITECH RECEPTOR USB BOLT", UNCLASSIFIED),
        ("casaroyal", "/Audio/Parlantes Bluetooth/", "JBL FLIP 6 AZUL", "audio"),
        ("casaroyal", "/Entretención/Gamer/Monitores/", 'Monitor Portátil 15,6" FHD IPS 60hz 4ms MGMPNOMAD Master-G', "monitores"),
        ("casaroyal", "/Computación/Accesorios y Periféricos/", "KENSINGTON MOUSE PAD / ALFOMBRILLA 90X42X03 CMS", UNCLASSIFIED),
        # Synthetic titles for cases the real stores do not cover yet
        ("otra", "/Tecnología/Audio/Audífonos/", "Audífonos On Ear Inalámbricos Marca X200 Blanco", "audio"),
        ("otra", "/Gamer/Accesorios/", "Teclado Gamer Slim Marca K900 Negro", "teclados"),
        ("otra", "/Gamer/Accesorios/", "Control Inalámbrico Para Consola", UNCLASSIFIED),
        ("otra", "/Tecnología/Audio/Audífonos/", "Audífonos Infantiles Mickey Mouse Rojo", "audio"),
        ("audiomusica", "/Audífonos/Monitoreo/", "Audífonos De Monitoreo Audio-Technica ATH-M40X", "audio"),
        ("audiomusica", "/Audífonos/Amplificadores de Audífonos/", "Amplificador Behringer HA400", "audio"),
        ("acerstore", "monitor gamer | monitores | monitores pc", 'Monitor Gamer KG271 27"', "monitores"),
        ("acerstore", "nitro", "Headset Nitro", "audio"),
        ("acerstore", "notebook", "Notebook Seminuevo Aspire Lite Ryzen 5", UNCLASSIFIED),
    ],
)
def test_project_rules_classify_real_titles(store, store_category, title, expected):
    assert classify(RULES, store, store_category, title) == expected


def test_first_matching_rule_wins_and_title_none_excludes():
    rules = [
        Rule(category="mouse", title_any=("mouse",), title_none=("pad",)),
        Rule(category="audio", store_category="audio"),
    ]
    assert classify(rules, "s", "/Audio/", "Mouse gamer") == "mouse"
    assert classify(rules, "s", "/Audio/", "Pad mouse") == "audio"
    assert classify(rules, "s", "/Otros/", "Pad mouse") == UNCLASSIFIED
    assert classify([], "s", None, "Cualquier cosa") == UNCLASSIFIED


def test_store_specific_rule_applies_only_to_that_store():
    rules = [Rule(category="audio", store="audiomusica")]
    assert classify(rules, "audiomusica", None, "Teclado Casio CT-S100") == "audio"
    assert classify(rules, "casaroyal", None, "Teclado Casio CT-S100") == UNCLASSIFIED


@pytest.mark.parametrize(
    "entry, message",
    [
        ({"category": "laptops", "title_any": ["x"]}, "no existe"),
        ({"category": "audio", "titel_any": ["x"]}, "desconocidos"),
        ({"category": "audio"}, "necesita"),
    ],
)
def test_invalid_rules_are_rejected(entry, message):
    with pytest.raises(RulesError, match=message):
        parse_rules({"rule": [entry]})
