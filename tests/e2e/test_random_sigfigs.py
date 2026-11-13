"""Randomized differential test of runtime significant figures (phc_sf_add, phc_print_dec_sf).

With a fixed seed, one program per precision declares [m] variables from random literals (1..18
digits, trailing zeros, exponents, ambiguous ints like 1200), combines them with + - * / and
exact int multipliers, and prints each result with the default --sigfigs=on. Built with -O0
so the runtime computes them (at -O1 the optimizer folds these constant expressions). The binary's output
must equal the TAC interpreter's line by line (Python decimal values + format_sigfigs, which caps
the printed count at the precision, so precision 7 exercises the cap).
A zero difference times a negative value is -0 in Python but 0 in the runtime (DESIGN.md §10),
so the oracle's zeros are compared without their sign.
"""

import io
import random
from decimal import Decimal
from pathlib import Path

import pytest

from physic import lexer_parser, toolchain
from physic.cli import main
from physic.ir import tac
from physic.ir.interp import run
from physic.semantic import checker, sigfigs

BUILD = Path(__file__).parent.parent.parent / "build" / "e2e"
PRECISIONS = (14, 7)

pytestmark = pytest.mark.skipif(not toolchain.available(),
                                reason="no x86-64 toolchain (Linux gcc or Docker image gcc:14)")


def literal(rng):
    """Random nonzero literal text with a varied significant-figure count, e.g. '-4.8200e-3'."""
    digits = str(rng.randrange(1, 10**rng.randint(1, 8))) + "0" * rng.choice([0, 0, 1, 2, 4])
    digits = digits[:18]
    sign = "-" if rng.random() < 0.2 else ""
    form = rng.random()
    if form < 0.15:
        return sign + digits                    # int literal: trailing zeros are not significant
    point = rng.randint(0, len(digits))
    text = f"{digits[:point] or '0'}.{digits[point:]}"
    if form < 0.6:
        text += f"e{rng.randint(-8, 8)}"
    return sign + text


def program(seed, count=200):
    rng = random.Random(seed)
    lines, base, pool = [], [], []
    for k in range(count):
        name = f"v{k}"
        kind = rng.random()
        if len(base) < 3 or kind < 0.3:
            expr = literal(rng)
            base.append(name)
        elif kind < 0.6:
            expr = f"{rng.choice(pool)} {rng.choice('+-')} {rng.choice(pool)}"
        elif kind < 0.75:
            n = rng.randint(1, 12)
            if rng.random() < 0.5:
                lines.append(f"    int i{k} = {n};")
                n = f"i{k}"
            expr = f"{rng.choice(pool)} {rng.choice('*/')} {n}"
        else:
            expr = f"{rng.choice(pool)} * {rng.choice(pool)} / {rng.choice(base)}"   # nonzero divisor
        pool.append(name)
        lines.append(f"    [m] {name} = {expr};")
        lines.append(f"    print({name});")
    return "int main() {\n" + "\n".join(lines) + "\n    return 0;\n}\n"


def unsigned_zero(line):
    number = line.split(" ")[0]
    return line.lstrip("-") if Decimal(number) == 0 else line


def test_random_sigfigs():
    sources, programs = {}, {}
    for p in PRECISIONS:
        name = f"random_sf_p{p}"
        sources[name] = program(seed=20261115 + p)
        path = BUILD / f"{name}.phc"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(sources[name], encoding="utf-8")
        out, err = io.StringIO(), io.StringIO()
        assert main([str(path), "--emit=asm", "-O0", f"--precision={p}"], out, err) == 0, err.getvalue()
        programs[name] = out.getvalue()
    results = toolchain.build_and_run_many(BUILD, programs)
    for p in PRECISIONS:
        name = f"random_sf_p{p}"
        prog, _ = checker.check(lexer_parser.parse(sources[name]))
        sigfigs.annotate(prog, warn=False)
        expected = run(tac.build(prog, sigfigs=True), p, sigfigs=True).splitlines()
        expected = [unsigned_zero(e) for e in expected]
        output, code = results[name]
        assert code == 0, output
        got = output.splitlines()
        assert len(got) == len(expected)
        prints = [s.strip() for s in sources[name].splitlines() if "print(" in s]
        for i, (g, e) in enumerate(zip(got, expected)):
            assert g == e, f"{name} line {i + 1}: {prints[i]}"
