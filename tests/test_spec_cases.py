"""The spec's required test table, one test per row (and per tricky case), named after the row.

Every test goes through the real CLI path (`run_source` = what `main` does after reading the file).
The E2E rows build and run real binaries (one toolchain call) and are skipped without a toolchain.
"""

import io
from pathlib import Path

import pytest

from physic import toolchain
from physic.cli import build_arg_parser, main, run_source

ROOT = Path(__file__).parent.parent
EXAMPLE = (ROOT / "examples" / "example.phc").read_text(encoding="utf-8")


def compile_text(body, *flags):
    """Compile `body` (wrapped in int main() unless it already is one) -> (exit code, stdout, stderr)."""
    source = body if "int main()" in body else f"int main() {{\n{body}\n    return 0;\n}}\n"
    args = build_arg_parser().parse_args(["spec.phc", "--no-interactive", *flags])
    out, err = io.StringIO(), io.StringIO()
    code = run_source(source, args, out, err, io.StringIO())
    return code, out.getvalue(), err.getvalue()


# ---------- Lexer / Parser ----------

def test_lexer_unexpected_character():
    code, _, err = compile_text("    [m] d = 100.0$;", "--emit=tokens")
    assert code == 2 and "spec.phc:2:18: error[LEX001]: unexpected character '$'" in err


def test_parser_missing_rsqb():
    code, _, err = compile_text("    [m/s^2 g = 9.81;", "--emit=ast")
    assert code == 2 and "spec.phc:2:12: error[SYN002]: expected ']'" in err


def test_parser_quantity_type():
    # the parser keeps [m/s^2] as a unit AST; units.py turns it into a QuantityType, shown by --emit=typed-ast
    code, out, _ = compile_text("    [m/s^2] g = 9.81;", "--emit=typed-ast")
    assert code == 0 and "QuantityType(dimension=(1,0,-2,0,0,0,0), scale=1" in out


# ---------- Semantic ----------

DECLS = "    [m] d = 100.0;\n    [s] t = 9.80;\n"


def test_semantic_cannot_add():
    code, _, err = compile_text(DECLS + "    auto x = d + t;", "--emit=typed-ast")
    assert code == 2 and "spec.phc:4:14: error[UNIT001]: cannot add m and s" in err


def test_semantic_cannot_assign():
    code, _, err = compile_text(DECLS + "    auto v = d / t;\n    [m] y = v;", "--emit=typed-ast")
    assert code == 2 and "spec.phc:5:5: error[UNIT004]: cannot assign m/s to m" in err


def test_semantic_cannot_compare():
    code, _, err = compile_text(DECLS + "    if (d < t) print(d);", "--emit=typed-ast")
    assert code == 2 and "spec.phc:4:9: error[UNIT003]: cannot compare m and s" in err


def test_semantic_ambiguous_sigfigs_warning():
    code, _, err = compile_text("    [m] h = 100;", "--emit=typed-ast")
    assert code == 0 and "spec.phc:2:13: warning[SF001]: ambiguous significant figures in '100'" in err


# ---------- Typo ----------

def test_typo_velocity_first_candidate():
    body = "    [m/s] velocity = 3.0;\n    [m] velocity2 = 1.0;\n    [s] t = 2.0;\n    [m] dist = velocty * t;"
    code, _, err = compile_text(body, "--emit=typed-ast")
    assert code == 2 and "spec.phc:5:16: error[SEM003]: 'velocty' is not declared" in err
    assert "[1] velocity  : m/s  <- dimension matches" in err


def test_typo_unknown_unit_candidates():
    code, _, err = compile_text("    [mx] z = 1.0;", "--emit=typed-ast")
    assert code == 2 and "spec.phc:2:6: error[UNIT005]: unknown unit 'mx'" in err
    assert "[1] m  : m " in err


# ---------- TAC / Opt ----------

def test_tac_unit_conversion():
    code, out, _ = compile_text(EXAMPLE, "--emit=tac")
    assert code == 0 and "  t2 = trip * 1000 (wide)\n  t3 = d + t2\n" in out


def test_opt_example_folded():
    code, out, _ = compile_text(EXAMPLE, "--emit=opt-tac")
    assert code == 0
    assert 'print 10.204081632653 sf=3 "m/s"' in out and 'print 2600.0 sf=2 "m"' in out   # v, total folded
    assert "_sf" not in out and "sf_add" not in out and "min" not in out


def test_precision_change_in_loop_keeps_sf_add():
    # tricky case: the count changes inside the loop, so -O1 must keep the runtime sf_add call
    code, out, _ = compile_text((ROOT / "tests" / "e2e" / "sf_loop.phc").read_text(encoding="utf-8"), "--emit=opt-tac")
    assert code == 0 and "call sf_add" in out


# ---------- tricky compile-time cases ----------

def test_joule_equals_newton_metre_allowed():
    code, out, _ = compile_text("    [J] e;\n    [N*m] tq;\n    e = tq;", "--emit=typed-ast")
    assert code == 0 and "display='J'" in out and "display='N*m'" in out


@pytest.mark.parametrize("precision", [0, 19])
def test_precision_out_of_range(precision, monkeypatch):
    # a full compile (-o) must fail before the toolchain is touched
    def never(*_):
        raise AssertionError("toolchain called")
    monkeypatch.setattr(toolchain, "assemble_and_link", never)
    out, err = io.StringIO(), io.StringIO()
    code = main([str(ROOT / "examples" / "example.phc"), f"--precision={precision}", "-o", "build/never"], out, err)
    assert code == 2
    assert err.getvalue() == f"physic: error[DRV002]: --precision must be between 1 and 18, got {precision}\n"


# ---------- E2E (real binaries) ----------

E2E = {
    "example_on": (EXAMPLE, [], "10.2 m/s\n2.6e3 m\n"),
    "example_off": (EXAMPLE, ["--sigfigs=off"], "10.204081632653 m/s\n2600.0 m\n"),
    "kmh_to_ms": ("    [km/h] a = 72.0;\n    [m/s] b = a;\n    print(b);", [], "20.0 m/s\n"),
    "joule_newton_metre": ("    [N] f = 2.0;\n    [m] r = 3.00;\n    [N*m] tq = f * r;\n    [J] e = tq;\n    print(e);",
                           [], "6.0 J\n"),
    "third_precision5": ("    print(1.0 / 3.0);", ["--sigfigs=off", "--precision=5"], "0.33333\n"),
    "third_default": ("    print(1.0 / 3.0);", ["--sigfigs=off"], "0.33333333333333\n"),
    "sf_changes_in_loop": ((ROOT / "tests" / "e2e" / "sf_loop.phc").read_text(encoding="utf-8"), [],
                           "10 m\n20 m\n30 m\n40 m\n9.2 m\n10.0 m\n10.8 m\n0.05 m\n"),
    "runtime_error": ("    print(1.5);\n    [s] z = 0.0;\n    print(2.0 / z);", ["--sigfigs=off"],
                      "1.5\nruntime error: decimal division by zero\n[exit 1]\n"),
}


@pytest.fixture(scope="module")
def e2e_results():
    if not toolchain.available():
        pytest.skip("no x86-64 toolchain (Linux gcc or Docker image gcc:14)")
    programs = {}
    for name, (body, flags, _) in E2E.items():
        code, asm, err = compile_text(body, "--emit=asm", *flags)
        assert code == 0, err
        programs[name] = asm
    return toolchain.build_and_run_many(ROOT / "build" / "spec", programs)


@pytest.mark.parametrize("name", E2E)
def test_e2e(name, e2e_results):
    output, code = e2e_results[name]
    assert output + (f"[exit {code}]\n" if code else "") == E2E[name][2]
