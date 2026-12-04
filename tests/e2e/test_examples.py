"""The demo programs in examples/: each is built at -O0 and -O1 (sig figs on and off) and run; the
output must equal the expected text below AND the TAC interpreter's output (the oracle).
typo_demo.phc is checked with --no-interactive (error, exit 1) and --auto-fix (then run)."""

import io
from pathlib import Path

import pytest

from physic import lexer_parser, toolchain
from physic.cli import build_arg_parser, main
from physic.ir import tac
from physic.ir.interp import _execute
from physic.semantic import sigfigs, typo

EXAMPLES = Path(__file__).parent.parent.parent / "examples"
BUILD = Path(__file__).parent.parent.parent / "build" / "examples"

EXPECTED = {
    ("example", "on"): "10.2 m/s\n2.6e3 m\n",
    ("example", "off"): "10.204081632653 m/s\n2600.0 m\n",
    ("projectile", "on"): "20.4 m\n25.5 m\n5.000 s\n10\n",
    ("projectile", "off"): "20.387359836901 m\n25.47500000 m\n5.000 s\n10\n",
    ("units_tour", "on"): "20.0 m/s\n1.500 kg\n7.3e3 s\n3.00 J\n30.0 kg*m/s\n",
    ("units_tour", "off"): "20.0 m/s\n1.5 kg\n7290.000 s\n3.0000 J\n30.00 kg*m/s\n",
    ("sigfigs_demo", "on"): "100.0 m\n100 m\n0.050 m\n100 m\n1e2 m\n14 m^2\n9.134 m\n123.5 m\n2.6e3 m\n"
                            "9.2 m\n10.0 m\n10.8 m\n",
    ("sigfigs_demo", "off"): "100.0 m\n100 m\n0.050 m\n100 m\n100 m\n13.7010 m^2\n9.134 m\n123.4567 m\n2600.0 m\n"
                             "9.25 m\n10.00 m\n10.75 m\n",
    ("typo_demo", "on"): "6.0 m\n1.5 s\n",     # after --auto-fix
    ("typo_demo", "off"): "6.00 m\n1.5 s\n",
}
LEVELS = ("-O0", "-O1")


def argv(name, mode):
    return [str(EXAMPLES / f"{name}.phc"), f"--sigfigs={mode}", "--auto-fix"]


def oracle(name, mode):
    """The TAC interpreter's output, through the same typo/sigfig passes as the compiler."""
    args = build_arg_parser().parse_args(argv(name, mode))
    source = (EXAMPLES / f"{name}.phc").read_text(encoding="utf-8")
    program, _ = typo.check_with_fixes(lexer_parser.parse(source), args, source, io.StringIO(), io.StringIO())
    sigfigs.annotate(program, warn=False)
    out = io.StringIO()
    _execute(tac.build(program, sigfigs=mode == "on"), args.precision, mode == "on", out)
    return out.getvalue()


@pytest.fixture(scope="module")
def results():
    if not toolchain.available():
        pytest.skip("no x86-64 toolchain (Linux gcc or Docker image gcc:14)")
    programs = {}
    for name, mode in EXPECTED:
        for level in LEVELS:
            out, err = io.StringIO(), io.StringIO()
            assert main([*argv(name, mode), "--emit=asm", level], out, err) == 0, err.getvalue()
            programs[f"{name}_{mode}{level}"] = out.getvalue()
    return toolchain.build_and_run_many(BUILD, programs)


@pytest.mark.parametrize("level", LEVELS)
@pytest.mark.parametrize("name, mode", EXPECTED, ids=lambda v: v)
def test_example(name, mode, level, results):
    assert results[f"{name}_{mode}{level}"] == (EXPECTED[name, mode], 0)
    assert oracle(name, mode) == EXPECTED[name, mode]


def test_typo_demo_without_fixing():
    out, err = io.StringIO(), io.StringIO()
    assert main([str(EXAMPLES / "typo_demo.phc"), "--no-interactive"], out, err) == 2
    assert err.getvalue().startswith(f"{EXAMPLES / 'typo_demo.phc'}:14:16: error[SEM003]: 'velocty' is not declared\n")
    assert "[1] velocity  : m/s  <- dimension matches" in err.getvalue()
