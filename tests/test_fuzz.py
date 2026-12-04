"""Robustness fuzz test: small random mutations of every example and test program must either
compile (up to --emit=asm) or fail with a CompileError / typo Stop, never with another exception.

Fixed seed, so a failure is reproducible: the test id names the mutant's index and the assert
message prints its source.
"""

import io
import random
import re
from pathlib import Path

import pytest

from physic.cli import build_arg_parser, compile_source, run_source
from physic.errors import CompileError
from physic.semantic.typo import Stop

ROOT = Path(__file__).parent.parent
SEEDS = sorted([*ROOT.glob("examples/*.phc"), *ROOT.glob("tests/**/*.phc")])
MUTANTS = 600
MODES = [["-O0", "--sigfigs=on"], ["-O1", "--sigfigs=on"], ["-O0", "--sigfigs=off"], ["-O1", "--sigfigs=off"]]

TOKEN = re.compile(r"[A-Za-z_][A-Za-z_0-9]*|\d+\.?\d*(?:[eE][+-]?\d+)?|\S")
# characters and tokens that tend to reach unusual parser/checker paths
PIECES = list("[](){};=+-*/^<>!.,0123456789e$") + [
    "m", "s", "km", "kg", "g", "h", "J", "N*m", "1", "auto", "int", "while", "if", "else", "print", "return",
    "0", "0.0", "1.0", "2.50", "1e300", "1e-300", "-1", "99999999999999999999.0",
    "9223372036854775807", "100", "xs", "i", "d", "[m]", "[1]", "/*", "*/", "//",
]


def mutate(rng, text):
    for _ in range(rng.choice([1, 1, 2, 3])):
        toks = list(TOKEN.finditer(text))
        # swap_tok (a token from the same program) keeps most mutants parseable, so later phases get fuzzed too
        op = rng.choice(["del_char", "ins_char", "rep_char", "del_tok", "dup_tok", "rep_tok", "dup_line",
                         "swap_tok", "swap_tok", "swap_tok"])
        if op == "dup_line":
            lines = text.split("\n")
            i = rng.randrange(len(lines))
            lines.insert(rng.randrange(len(lines) + 1), lines[i])
            text = "\n".join(lines)
        elif op.endswith("_tok") and toks:
            t = rng.choice(toks)
            new = {"del_tok": "", "dup_tok": t.group() + " " + t.group(), "rep_tok": rng.choice(PIECES),
                   "swap_tok": rng.choice(toks).group()}[op]
            text = text[:t.start()] + new + text[t.end():]
        else:
            i = rng.randrange(len(text) + 1)
            piece = rng.choice(PIECES)
            if op == "del_char":
                text = text[:i] + text[i + 1:]
            elif op == "ins_char":
                text = text[:i] + piece + text[i:]
            else:
                text = text[:i] + piece + text[i + 1:]
    return text


def _mutants():
    rng = random.Random(9204)
    sources = [p.read_text(encoding="utf-8") for p in SEEDS]
    return [mutate(rng, rng.choice(sources)) for _ in range(MUTANTS)]


MUTANT_SOURCES = _mutants()


def compile_ok_or_error(source, flags):
    args = build_arg_parser().parse_args(["fuzz.phc", "--emit=asm", "--no-interactive", *flags])
    try:
        compile_source(source, args, io.StringIO(), io.StringIO(), io.StringIO())
    except (CompileError, Stop):
        pass


@pytest.mark.parametrize("index", range(0, MUTANTS, 50), ids=lambda i: f"mutants{i}-{i + 49}")
def test_mutants_never_crash(index):
    for source in MUTANT_SOURCES[index:index + 50]:
        for flags in MODES:
            try:
                compile_ok_or_error(source, flags)
            except Exception as e:   # noqa: BLE001 - any other exception is the bug
                pytest.fail(f"{type(e).__name__}: {e} with {flags} on:\n{source}")


def test_mutants_exit_0_or_2_through_cli():
    # what run.sh sees: a cheap subset through the CLI path, where exit 1 would mean a compiler bug
    args = build_arg_parser().parse_args(["fuzz.phc", "--emit=asm", "--no-interactive"])
    for source in MUTANT_SOURCES[::10]:
        assert run_source(source, args, io.StringIO(), io.StringIO(), io.StringIO()) in (0, 2), source


# Crashes found by fuzzing (and by probing the limits around them), each now a clean CompileError.
REGRESSIONS = {
    "huge_exponent": ("print(1.5e-12 + 3.0e922337203685477580712);",
                      "fuzz.phc:2:21: error[LEX005]: decimal literal exponent"),
    "exponent_digits": ("print(1.0e" + "1" * 5000 + ");", "decimal literal exponent is out of range"),
    "int_leading_zeros": ("int a = " + "0" * 5000 + "1; print(a);", None),
    "dec_leading_zeros": ("[m] a = " + "0" * 5000 + "1.5; print(a);", None),
    "unit_exponent": ("[km^9999] a = 1.0;",
                      "fuzz.phc:2:9: error[UNIT007]: unit exponent must be at most 9, found '9999'"),
    "nested_unit_pow": ("[((((km)^9)^9)^9)^9] a = 1.0;", "fuzz.phc:2:7: error[UNIT006]: unit scale is too large"),
    "array_size": ("[m] xs[99999999999999]; xs[0] = 1.0;",
                   "fuzz.phc:2:5: error[SEM006]: array size must be between 1 and 100000"),
    "array_size_digits": ("int xs[" + "9" * 5000 + "];", "array size must be between 1 and 100000"),
    "deep_negation": ("int a = " + "-" * 5000 + "1;", "fuzz.phc: error[SYN005]: program is nested too deeply"),
    "deep_if": ("if (1) " * 3000 + "print(1);", "fuzz.phc: error[SYN005]: program is nested too deeply"),
}


@pytest.mark.parametrize("name", REGRESSIONS)
def test_fuzz_regression(name):
    body, expected = REGRESSIONS[name]
    source = f"int main() {{\n    {body}\n    return 0;\n}}\n"
    args = build_arg_parser().parse_args(["fuzz.phc", "--emit=asm", "--no-interactive"])
    try:
        assert compile_source(source, args, io.StringIO(), io.StringIO(), io.StringIO()) == 0
        assert expected is None
    except CompileError as e:
        assert expected is not None and expected in e.format("fuzz.phc")
