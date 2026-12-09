import pytest

from physic.decimal_lit import int_literal_sigfigs, parse_decimal


@pytest.mark.parametrize("text, expected", [
    ("100.0", (1000, -1, 4)),
    ("9.80", (980, -2, 3)),
    ("1.00e2", (100, 0, 3)),
    ("100.", (100, 0, 3)),
    (".5", (5, -1, 1)),
    ("0.050", (50, -3, 2)),
    ("3E-4", (3, -4, 1)),
    ("1e2", (1, 2, 1)),
    ("0.0", (0, -1, 1)),
])
def test_parse_decimal(text, expected):
    assert parse_decimal(text) == expected


@pytest.mark.parametrize("value, expected", [
    (100, (1, True)),
    (25, (2, False)),
    (120, (2, True)),
    (0, (1, False)),
])
def test_int_literal_sigfigs(value, expected):
    assert int_literal_sigfigs(value) == expected


def test_out_of_range_is_left_to_the_checker():
    # parse_decimal never raises; the checker turns these into SEM014/SEM015 at the literal's position
    assert parse_decimal("9223372036854775807.")[0] == 2**63 - 1
    assert parse_decimal("9223372036854775808.")[0] > 2**63 - 1
    assert parse_decimal("9" * 5000 + ".0")[0] > 2**63 - 1   # int() refuses digit strings over int_max_str_digits
    assert abs(parse_decimal("1.0e" + "9" * 5000)[1]) > 999
