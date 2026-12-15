import pytest

from app.grouping import brand_key, colors, condition, group_key, model_key


def test_same_product_in_two_stores_gets_same_key():
    # A real Casa Royal title vs the same product written the way another store might.
    casaroyal = group_key("LOGITECH MOUSE LOGITECH G305 BLUE", "LOGITECH")
    other = group_key("Mouse Gamer Inalámbrico Logitech G305 Azul", "Logitech")
    assert casaroyal is not None and casaroyal == other


def test_brand_spelling_differences_are_normalised():
    assert brand_key("Audio-Technica") == brand_key("Audiotechnica") == "audiotechnica"
    assert brand_key("JBL") == brand_key("Jbl")
    assert group_key("Audífonos JBL Tune 530BT Blanco", "Jbl") == group_key("JBL TUNE 530BT BLANCO", "JBL")


@pytest.mark.parametrize(
    "a, b",
    [
        # Different colour
        (("Mouse Logitech G305 Azul", "Logitech"), ("Mouse Logitech G305 Negro", "Logitech")),
        # Colour known in one, unknown in the other: in doubt, keep apart
        (("Mouse Logitech G305 Azul", "Logitech"), ("Mouse Logitech G305", "Logitech")),
        # Refurbished vs new (real Acer titles)
        (('Monitor Gamer 2K XV271U 27" -Seminuevo', "Acer"), ('Monitor Gamer 2K XV271U 27"', "Acer")),
        # Different model with the same base code
        (("Mouse Logitech G502 X Plus", "Logitech"), ("Mouse Logitech G502 Hero", "Logitech")),
        # Same code, different brand
        (("Audífonos ABC X100", "Marca1"), ("Audífonos ABC X100", "Marca2")),
    ],
)
def test_doubtful_pairs_stay_apart(a, b):
    assert group_key(*a) != group_key(*b)


@pytest.mark.parametrize(
    "title",
    [
        "Audífonos Bluetooth Motorola Moto Buds 065 Negro",  # only a plain number
        "JBL FLIP AZUL",  # no code at all
        "Parlante 65W 2.4GHz BT5.3 IPX6 RGB",  # only specifications
    ],
)
def test_no_model_means_no_group(title):
    assert group_key(title, "Marca") is None


def test_no_brand_means_no_group():
    assert group_key("Mouse G305 Azul", None) is None
    assert group_key("Mouse G305 Azul", "  ") is None


def test_model_extraction():
    assert model_key("REDRAGON MOUSE GAMER GRIFFIN M607 BLACK RGB 7200 DPI ALAMBRICO", "REDRAGON") == "M607"
    assert model_key("Mouse 7200DPI 144Hz 2K 1920x1080", None) is None
    assert model_key("Audífonos De Monitoreo Audio-Technica ATH-M40X", "Audiotechnica") == "ATHM40X"
    assert model_key('Monitor 23,8" KC242Y G0bi', "Acer") == "G0BI+KC242Y"
    assert model_key("LOGITECH KIT TECLADO Y MOUSE MK250 BLUETOOTH", "LOGITECH") == "MK250"
    assert model_key("Teclado Logitech G515 TKL Blanco", "Logitech") == "G515TKL"


def test_colors_and_condition():
    assert colors("PHILCO MOUSE INALAMBRICO SPK7314 BLANCO/ROSADO") == ("blanco", "rosado")
    assert colors("Mouse Grafito") == colors("Mouse Graphite") == ("gris",)
    assert condition("Notebook Seminuevo Aspire Lite") == "reacondicionado"
    assert condition("Monitor PC 21.5\" SA222Q - Seminuevo") == "reacondicionado"
    assert condition("Monitor Gamer KG271") == "nuevo"
