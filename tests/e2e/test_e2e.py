"""End-to-end tests: tests/e2e/<name>.phc is compiled to x86-64 at -O0 and -O1, linked with
runtime.s, and run.

Its stdout+stderr (+ `[exit N]` if nonzero) must equal <name>.expected AND the TAC interpreter's
output for the same flags (the oracle). All programs are built and run with one toolchain call.
Skipped when there is no toolchain (no Linux gcc and no Docker with gcc:14).
"""

import io
import os
import shlex
from pathlib import Path

import pytest

from physic import lexer_parser, toolchain
from physic.cli import build_arg_parser, main
from physic.ir import tac
from physic.ir.interp import TacRuntimeError, _execute
from physic.semantic import checker, sigfigs

HERE = Path(__file__).parent
BUILD = HERE.parent.parent / "build" / "e2e"
CASES = sorted(HERE.glob("*.phc"))
LEVELS = ("-O0", "-O1")

pytestmark = pytest.mark.skipif(not toolchain.available(),
                                reason="no x86-64 toolchain (Linux gcc or Docker image gcc:14)")


def flags(path):
    first = path.read_text(encoding="utf-8").splitlines()[0]
    return shlex.split(first.split("args:", 1)[1]) if first.startswith("// args:") else []


def oracle(path):
    """What the TAC interpreter prints for the program, in the same format as the binary."""
    args = build_arg_parser().parse_args([str(path), *flags(path)])
    program, _ = checker.check(lexer_parser.parse(path.read_text(encoding="utf-8")))
    sigfigs.annotate(program, warn=False)
    on = args.sigfigs == "on"
    func = tac.build(program, sigfigs=on)
    out = io.StringIO()
    try:
        _execute(func, args.precision, on, out)
    except TacRuntimeError as e:
        return out.getvalue() + f"{e}\n[exit 1]\n"
    return out.getvalue()


@pytest.fixture(scope="module")
def results():
    programs = {}
    for path in CASES:
        for level in LEVELS:
            out, err = io.StringIO(), io.StringIO()
            assert main([str(path), "--emit=asm", level, *flags(path)], out, err) == 0, err.getvalue()
            programs[f"{path.stem}{level}"] = out.getvalue()
    return toolchain.build_and_run_many(BUILD, programs)


@pytest.mark.parametrize("level", LEVELS)
@pytest.mark.parametrize("path", CASES, ids=lambda p: p.stem)
def test_e2e(path, level, results):
    output, code = results[f"{path.stem}{level}"]
    actual = output + (f"[exit {code}]\n" if code else "")
    expected_path = path.with_suffix(".expected")
    if os.environ.get("UPDATE_GOLDEN") and level == "-O0":
        expected_path.write_text(actual, encoding="utf-8", newline="\n")
    assert actual == expected_path.read_text(encoding="utf-8")
    assert actual == oracle(path)
