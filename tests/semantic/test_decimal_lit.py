import pytest

from physic.decimal_lit import int_literal_sigfigs, parse_decimal
from physic.errors import CompileError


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


def test_coefficient_must_fit_int64():
    assert parse_decimal("9223372036854775807.")[0] == 2**63 - 1
    with pytest.raises(CompileError) as e:
        parse_decimal("9223372036854775808.", 3, 5)
    assert (e.value.kind, e.value.line, e.value.col) == ("LexError", 3, 5)


def test_huge_literal_is_a_lex_error_not_a_crash():
    # int() refuses digit strings longer than Python's int_max_str_digits (4300)
    with pytest.raises(CompileError, match="too many digits"):
        parse_decimal("9" * 5000 + ".0")
