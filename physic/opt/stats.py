"""-O0 vs -O1 instruction counts as a markdown table: `python -m physic.opt.stats [files...]`.

Default programs: examples/example.phc, then tests/e2e/*.phc (with their `// args:` flags).
Columns: static TAC instructions (labels excluded), generated asm instructions (labels,
directives, comments and blank lines excluded), and TAC instructions executed by the interpreter.
"""

import io
import shlex
import sys
from pathlib import Path

from .. import lexer_parser
from ..cli import build_arg_parser
from ..codegen import x86_64
from ..ir import tac as T
from ..ir.interp import TacRuntimeError, _execute
from ..semantic import checker, sigfigs
from . import optimize

ROOT = Path(__file__).resolve().parents[2]


def tac_count(func):
    return sum(not isinstance(i, T.Label) for i in func.code)


def asm_count(text):
    lines = (line.strip() for line in text.splitlines())
    return sum(1 for s in lines if s and not s.startswith((".", "#")) and not s.endswith(":"))


def steps(func, precision, on):
    stats = {}
    try:
        _execute(func, precision, on, io.StringIO(), stats)
    except TacRuntimeError:
        pass        # div_by_zero programs: count up to the error
    return stats["steps"]


def measure(path):
    source = path.read_text(encoding="utf-8")
    first = source.splitlines()[0]
    extra = shlex.split(first.split("args:", 1)[1]) if first.startswith("// args:") else []
    args = build_arg_parser().parse_args([str(path), *extra])
    program, _ = checker.check(lexer_parser.parse(source))
    sigfigs.annotate(program, warn=False)
    on = args.sigfigs == "on"
    f0 = T.build(program, sigfigs=on)
    f1 = optimize(f0, args.precision)
    return [(tac_count(f), asm_count(x86_64.generate(f, args.precision)), steps(f, args.precision, on))
            for f in (f0, f1)]


def pct(a, b):
    return f"{(a - b) / a * 100:.0f}%" if a else "-"


def table(paths):
    rows = ["| 프로그램 | TAC -O0 | TAC -O1 | 감소 | asm -O0 | asm -O1 | 감소 | 실행 TAC -O0 | 실행 TAC -O1 | 감소 |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    total = [[0] * 3, [0] * 3]
    for path in paths:
        o0, o1 = measure(path)
        for t, m in zip(total, (o0, o1)):
            for k in range(3):
                t[k] += m[k]
        rows.append(_row(f"`{path.stem}`", o0, o1))
    rows.append(_row("**합계**", *total))
    return "\n".join(rows)


def _row(name, o0, o1):
    return f"| {name} | " + " | ".join(f"{o0[k]} | {o1[k]} | {pct(o0[k], o1[k])}" for k in range(3)) + " |"


if __name__ == "__main__":
    files = [Path(p) for p in sys.argv[1:]] or [ROOT / "examples" / "example.phc",
                                                 *sorted((ROOT / "tests" / "e2e").glob("*.phc"))]
    unique = {}     # tests/e2e/example_on.phc is the spec example again: count it once
    for p in files:
        unique.setdefault(p.read_text(encoding="utf-8"), p)
    files = list(unique.values())
    sys.stdout.reconfigure(encoding="utf-8")
    print(table(files))
