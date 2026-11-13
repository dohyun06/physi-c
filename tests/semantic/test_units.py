from fractions import Fraction

import pytest

from physic import lexer_parser
from physic.errors import CompileError
from physic.units import eval_unit, split_symbol


def unit(text):
    """Parse `[text] x;` and evaluate its unit expression."""
    prog = lexer_parser.parse(f"int main() {{ [{text}] x; }}")
    return eval_unit(prog.funcs[0].body.stmts[0].type.unit)


def test_spec_case_m_per_s2():
    q = unit("m/s^2")
    assert q.dimension == (1, 0, -2, 0, 0, 0, 0) and q.scale == 1
    assert repr(q) == "QuantityType(dimension=(1,0,-2,0,0,0,0), scale=1, display='m/s^2')"


def test_whole_symbol_wins_over_prefix():
    assert split_symbol("m") == ("", "m")
    assert split_symbol("min") == ("", "min")
    assert split_symbol("mm") == ("m", "m")
    assert split_symbol("kg") == ("k", "g")
    assert split_symbol("mx") is None


def test_kg_is_the_si_mass_unit():
    assert unit("kg").scale == 1
    assert unit("g").scale == Fraction(1, 1000)


def test_km_per_h_scale():
    q = unit("km/h")
    assert q.dimension == (1, 0, -1, 0, 0, 0, 0)
    assert q.scale == Fraction(5, 18)
    assert str(q) == "km/h"


def test_power_and_parentheses():
    q = unit("(km/h)^2")
    assert q.dimension == (2, 0, -2, 0, 0, 0, 0)
    assert q.scale == Fraction(25, 324)
    assert str(q) == "km^2/h^2"
    assert unit("m^-1").dimension == (-1, 0, 0, 0, 0, 0, 0)
    assert str(unit("1/s")) == "1/s"


def test_joule_equals_newton_metre_dimension():
    # Known limitation: J and N*m cannot be told apart.
    assert unit("J").dimension == unit("N*m").dimension
    assert unit("N").dimension == unit("kg*m/s^2").dimension


def test_unknown_unit():
    with pytest.raises(CompileError, match="unknown unit 'mx'"):
        unit("mx")
