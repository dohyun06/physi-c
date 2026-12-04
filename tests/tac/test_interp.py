"""TAC interpreter tests: results are checked against the same computation in Python decimal."""

from decimal import ROUND_HALF_EVEN, Context, Decimal
from pathlib import Path

import pytest

from physic import lexer_parser
from physic.ir import tac
from physic.ir.interp import TacRuntimeError, _execute, format_sigfigs, run
from physic.semantic import checker, sigfigs

EXAMPLE = (Path(__file__).parent / "example_on.phc").read_text(encoding="utf-8")


def run_vars(func):
    """Execute without printing and return the final variables (sf values included)."""
    return _execute(func, 14, True, None)


def build(src, sf=False):
    program, _ = checker.check(lexer_parser.parse(src))
    sigfigs.annotate(program, warn=False)
    return tac.build(program, sigfigs=sf)


def main(body):
    return "int main() {\n" + body + "\n}\n"


def test_spec_example():
    ctx = Context(prec=14, rounding=ROUND_HALF_EVEN)
    v = ctx.divide(Decimal("100.0"), Decimal("9.80"))
    total = ctx.add(Decimal("100.0"), ctx.multiply(Decimal("2.5"), 1000))
    assert run(build(EXAMPLE)) == f"{v:f} m/s\n{total:f} m\n" == "10.204081632653 m/s\n2600.0 m\n"


def test_kmh_to_ms():
    assert run(build(main("[km/h] a = 72.0; [m/s] b = a; print(b);"))) == "20.0 m/s\n"


@pytest.mark.parametrize("precision, expected", [(5, "0.33333"), (14, "0.33333333333333")])
def test_precision(precision, expected):
    assert run(build(main("print(1.0 / 3.0);")), precision) == expected + "\n"
    assert expected == str(Context(prec=precision).divide(Decimal("1.0"), Decimal("3.0")))


def test_int_arithmetic():
    src = main("int a = -7; int b = 2; print(a / b); print(7 / -2); print(a * b - 3); print(-a + 1);")
    assert run(build(src)) == "-3\n-3\n-17\n8\n"


def test_division_by_zero():
    with pytest.raises(TacRuntimeError, match="division by zero"):
        run(build(main("int a = 0; print(1 / a);")))
    with pytest.raises(TacRuntimeError, match="division by zero"):
        run(build(main("[m] a = 0.0; print(1.0 / a);")))


def test_decimal_loop_sum():
    src = main("[m] s = 0.0; int i = 0; while (i < 10) { s = s + 0.1; i = i + 1; } print(s);")
    expected = Decimal("0.0")
    for _ in range(10):
        expected += Decimal("0.1")
    assert run(build(src)) == f"{expected:f} m\n" == "1.0 m\n"


def test_example_sigfigs():
    env = run_vars(build(EXAMPLE, sf=True))
    assert env["v_sf"] == 3        # min(4, 3)
    assert env["total_sf"] == 2    # 100.0 + 2500: lsd max(-1, 2) = 2, msd(2600.0) = 3
    assert env["xs_sf"] == [2, 2, 2]


def test_loop_sf_changes():
    # 0.5 (1 sf) + 4.0 -> 4.5 (2), 8.5 (2), 12.5 (3): the last digit stays at 10^-1
    src = main("[m] s = 0.5; int i = 0; while (i < 3) { s = s + 4.0; i = i + 1; }")
    env = run_vars(build(src, sf=True))
    assert env["s"] == Decimal("12.5") and env["s_sf"] == 3


@pytest.mark.parametrize("x, n, expected", [
    ("10.204081632653", 3, "10.2"),
    ("2600.0", 2, "2.6e3"),         # lsd at 10^2: scientific
    ("100", 3, "100"),              # lsd at 10^0: plain
    ("100", 2, "1.0e2"),
    ("100.00", 1, "1e2"),           # one figure: no point
    ("9.96", 2, "10"),              # rounding carries to 1.0E+1, lsd 10^0
    ("99.96", 2, "1.0e2"),          # carries to 1.0E+2, lsd 10^1
    ("0.0012345", 3, "0.00123"),
    ("2.5", 3, "2.50"),             # padded to 3 digits
    ("-2600.0", 2, "-2.6e3"),
    ("1234.5", 4, "1234"),          # HALF_EVEN tie -> even
    ("1235.5", 4, "1236"),
    ("5.0", 99, "5.0"),             # exact: like --sigfigs=off
    ("0.0", 1, "0.0"),              # zero keeps its exponent
    ("123456789012345678901", 20, "1.23456789012345679e20"),   # n' = min(n, precision 18)
])
def test_format_sigfigs(x, n, expected):
    assert format_sigfigs(Decimal(x), n, 18) == expected


@pytest.mark.parametrize("x, n, precision, expected", [
    ("2.4691", 9, 5, "2.4691"),         # not padded to 9 figures: only 5 were computed
    ("2.46913578", 9, 5, "2.4691"),
    ("2600.0", 2, 5, "2.6e3"),          # n below the precision: unchanged
    ("5.0", 99, 1, "5.0"),              # exact: like --sigfigs=off
])
def test_format_sigfigs_capped_at_precision(x, n, precision, expected):
    assert format_sigfigs(Decimal(x), n, precision) == expected


def test_print_with_sigfigs():
    assert run(build(EXAMPLE, sf=True), sigfigs=True) == "10.2 m/s\n2.6e3 m\n"


@pytest.mark.parametrize("index", ["-1", "3"])
def test_out_of_bounds_index_is_a_runtime_error(index):
    # a Python list would quietly accept -1; the oracle must not
    with pytest.raises(TacRuntimeError, match="out of bounds"):
        run(build(main(f"    int xs[3];\n    int i = {index};\n    print(xs[i]);")))


def test_exact_zero_does_not_limit_sf_add():
    # Codex review: with EXACT=99 as a real count, z's fake last digit (1e-98) beat a's (1e-101)
    env = run_vars(build(main("    [m] z;\n    [m] a = 1.2e-100;\n    auto b = z + a;"), sf=True))
    assert env["b_sf"] == 2
