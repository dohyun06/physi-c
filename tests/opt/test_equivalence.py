"""The optimizer must not change what a program does: for every test program, and for random
programs, the TAC interpreter's output (stdout + runtime error) is the same before and after
optimize(), with sigfigs on and off and at two precisions (folding depends on the precision).
"""

import io
import random
from pathlib import Path

import pytest

from physic import lexer_parser
from physic.errors import CompileError
from physic.ir import tac
from physic.ir.interp import TacRuntimeError, _execute
from physic.opt import optimize
from physic.semantic import checker, sigfigs

TESTS = Path(__file__).parent.parent
PROGRAMS = sorted(p for d in ("tac", "opt", "e2e") for p in (TESTS / d).glob("*.phc"))
MODES = [(on, p) for on in (True, False) for p in (14, 5)]


def lower(source, on):
    program, _ = checker.check(lexer_parser.parse(source))
    sigfigs.annotate(program, warn=False)
    return tac.build(program, sigfigs=on)


def output(func, precision, on, stats=None):
    out = io.StringIO()
    try:
        _execute(func, precision, on, out, stats)
    except TacRuntimeError as e:
        return out.getvalue() + f"{e}\n"
    return out.getvalue()


def check(source, on, precision):
    func = lower(source, on)
    before, after = {}, {}
    expected = output(func, precision, on, before)
    assert output(optimize(func, precision), precision, on, after) == expected
    assert after["steps"] <= before["steps"]


@pytest.mark.parametrize("on, precision", MODES)
@pytest.mark.parametrize("path", PROGRAMS, ids=lambda p: f"{p.parent.name}/{p.stem}")
def test_program(path, on, precision):
    source = path.read_text(encoding="utf-8")
    try:
        lower(source, on)
    except CompileError:
        pytest.skip("does not compile")
    check(source, on, precision)


def test_optimize_does_not_mutate():
    func = lower((TESTS / "tac" / "example_on.phc").read_text(encoding="utf-8"), True)
    text = str(func), list(map(str, func.code)), dict(func.vars)
    optimize(func, 14)
    assert (str(func), list(map(str, func.code)), dict(func.vars)) == text


# ---------- random programs ----------

def random_program(rng, count=40):
    """Straight-line code, bounded while loops and ifs over int and [m] variables.
    Divisors may be zero, so runtime errors are compared too."""
    ints, decs = ["a", "b", "c"], ["x", "y", "z"]
    lines = ["int a = 3;", "int b = -2;", "int c = 0;", "int k0 = 0;", "int k1 = 0;", "int arr[4];",
             "[m] x = 1.25;", "[m] y = 0.0;", "[m] z = 12.0e3;", "[m] ds[3];"]

    def divisor(any_):
        # mostly a nonzero constant, so a run rarely stops at the first division by zero
        return rng.choice(any_) if rng.random() < 0.1 else rng.choice(["2", "-3", "7"])

    def iexpr():
        r = rng.random()
        if r < 0.3:
            return str(rng.randint(-3, 9))
        if r < 0.45:
            return "arr[" + str(rng.randint(0, 3)) + "]"
        if r < 0.75:
            return rng.choice(ints)
        op = rng.choice("+-*/")
        right = divisor(ints + ['0', '1', '2']) if op == '/' else rng.choice(ints + ['0', '1'])
        return f"{rng.choice(ints)} {op} {right}"

    def dexpr():
        r = rng.random()
        lit = rng.choice(["0.5", "2.0", "1.23456789", "0.0", "300.", "7.5e-3", "1"])
        if r < 0.3:
            return lit
        if r < 0.4:
            return "ds[" + str(rng.randint(0, 2)) + "]"
        if r < 0.6:
            return rng.choice(decs)
        if r < 0.7:
            return f"{rng.choice(decs)} {rng.choice('+-')} {rng.choice(decs + [lit])}"
        op = rng.choice("*/")
        return f"{rng.choice(decs)} {op} {divisor(ints + [lit]) if op == '/' else rng.choice(ints + [lit])}"

    def cond():
        if rng.random() < 0.5:
            return f"{rng.choice(ints)} {rng.choice(['<', '>', '==', '!='])} {rng.randint(-2, 4)}"
        return f"{rng.choice(decs)} {rng.choice(['<', '>=', '!='])} {rng.choice(['1.0', 'x', '0.0'])}"

    def stmt(depth):
        r = rng.random()
        if r < 0.3:
            return f"{rng.choice(ints)} = {iexpr()};"
        if r < 0.55:
            return f"{rng.choice(decs)} = {dexpr()};"
        if r < 0.62:
            return f"arr[{rng.randint(0, 3)}] = {iexpr()};"
        if r < 0.67:
            return f"ds[{rng.randint(0, 2)}] = {dexpr()};"
        if r < 0.8:
            return f"print({rng.choice(ints + decs)});"
        if depth > 1:
            return f"print({dexpr()});"
        body = " ".join(stmt(depth + 1) for _ in range(rng.randint(1, 3)))
        if r < 0.9:
            other = f" else {{ {stmt(depth + 1)} }}" if rng.random() < 0.5 else ""
            return f"if ({cond()}) {{ {body} }}{other}"
        k = f"k{depth}"
        return f"{k} = 0; while ({k} < {rng.randint(0, 4)}) {{ {body} {k} = {k} + 1; }}"

    lines += [stmt(0) for _ in range(count)]
    lines += [f"print({v});" for v in ints + decs]
    return "int main() {\n    " + "\n    ".join(lines) + "\n    return 0;\n}\n"


@pytest.mark.parametrize("seed", range(60))
def test_random_programs(seed):
    source = random_program(random.Random(20261114 + seed))
    for on, precision in MODES:
        check(source, on, precision)
