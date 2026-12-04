"""Randomized differential test of the assembly decimal runtime against Python's decimal module.

With a fixed seed, one program per precision prints ~200 random expressions (+ - * / and unary -
on literals with 1..19 digits and exponents up to +-60, some nested so rounded results feed
later operations). Built with -O0: at -O1 the constant expressions would be folded at compile
time and the runtime would not be exercised. The expected lines are computed here directly with Python decimal.
"""

import io
import random
from decimal import ROUND_HALF_EVEN, Context, Decimal
from pathlib import Path

import pytest

from physic import toolchain
from physic.cli import main

BUILD = Path(__file__).parent.parent.parent / "build" / "e2e"
PRECISIONS = (14, 7, 18)
OPS = "+-*/"

pytestmark = pytest.mark.skipif(not toolchain.available(),
                                reason="no x86-64 toolchain (Linux gcc or Docker image gcc:14)")


def literal(rng):
    """Random nonzero literal text, e.g. '4821.07e-13' (coefficient fits int64)."""
    digits = str(rng.randrange(1, 10**rng.randint(1, 18)))
    point = rng.randint(0, len(digits))
    exp = rng.choice([rng.randint(-5, 5), rng.randint(-25, 25), rng.randint(-60, 60)])
    return f"{digits[:point] or '0'}.{digits[point:]}e{exp}"


def expression(rng, ctx, depth):
    """(source text, Decimal value) of a random expression; nonzero divisors only."""
    if depth == 0 or rng.random() < 0.3:
        text = literal(rng)
        if rng.random() < 0.2:
            return f"-{text}", ctx.minus(Decimal(text))
        return text, Decimal(text)
    op = rng.choice(OPS)
    a, va = expression(rng, ctx, depth - 1)
    b, vb = expression(rng, ctx, depth - 1)
    while op == "/" and vb == 0:
        b, vb = expression(rng, ctx, depth - 1)
    fn = {"+": ctx.add, "-": ctx.subtract, "*": ctx.multiply, "/": ctx.divide}[op]
    return f"({a} {op} {b})", fn(va, vb)


def program(precision, seed, count=200):
    rng = random.Random(seed)
    ctx = Context(prec=precision, rounding=ROUND_HALF_EVEN)
    lines, expected = [], []
    while len(lines) < count:
        text, value = expression(rng, ctx, rng.randint(1, 3))
        if value.is_zero():
            continue    # the runtime prints -0 as 0 (DESIGN.md §10); keep zeros out of the oracle
        lines.append(f"    print({text});")
        expected.append(format(value, "f"))
    return "int main() {\n" + "\n".join(lines) + "\n    return 0;\n}\n", expected


def test_random_decimal():
    sources, expected, programs = {}, {}, {}
    for p in PRECISIONS:
        name = f"random_p{p}"
        sources[name], expected[name] = program(p, seed=20261114 + p)
        path = BUILD / f"{name}.phc"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(sources[name], encoding="utf-8")
        out, err = io.StringIO(), io.StringIO()
        code = main([str(path), "--emit=asm", "-O0", "--sigfigs=off", f"--precision={p}"], out, err)
        assert code == 0, err.getvalue()
        programs[name] = out.getvalue()
    results = toolchain.build_and_run_many(BUILD, programs)
    for name, lines in expected.items():
        output, code = results[name]
        assert code == 0, output
        got = output.splitlines()
        assert len(got) == len(lines)
        for i, (g, e) in enumerate(zip(got, lines)):
            assert g == e, f"{name} line {i + 1}: {sources[name].splitlines()[i + 1].strip()}"
