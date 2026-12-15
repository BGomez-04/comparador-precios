from decimal import Decimal

import pytest

from app.validation import clean_https_url, clean_text, parse_price_clp


@pytest.mark.parametrize(
    "value, expected",
    [
        (Decimal("11990.0"), 11990),
        (Decimal("11990.5"), 11991),
        (29990, 29990),
        ("29990.00", 29990),
        (Decimal("0"), None),
        (Decimal("0.0"), None),
        ("-5", None),
        (None, None),
        ("", None),
        ("abc", None),
        (True, None),
        (Decimal("NaN"), None),
        (Decimal("100000001"), None),
    ],
)
def test_parse_price_clp(value, expected):
    result = parse_price_clp(value)
    assert result == expected
    if result is not None:
        assert type(result) is int


def test_parse_price_refuses_float():
    with pytest.raises(TypeError):
        parse_price_clp(11990.0)


def test_clean_text_collapses_whitespace_and_control_chars():
    assert clean_text("  Mouse\n\tG305\x00 Azul  ", 100) == "Mouse G305 Azul"
    assert clean_text("x" * 50, 10) == "x" * 10
    assert clean_text("   ", 10) is None
    assert clean_text(123, 10) is None


def test_clean_https_url():
    assert clean_https_url("https://www.casaroyal.cl/p", host="www.casaroyal.cl") == "https://www.casaroyal.cl/p"
    assert clean_https_url("http://www.casaroyal.cl/p") is None
    assert clean_https_url("javascript:alert(1)") is None
    assert clean_https_url("https://evil.example/p", host="www.casaroyal.cl") is None
    assert clean_https_url(None) is None
