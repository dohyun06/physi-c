"""Golden-file tests: tests/<phase>/<name>.phc is compiled with the phase's --emit and
stdout+stderr (+ exit code if nonzero) is compared to <name>.expected.

A first line `// args: ...` adds extra CLI flags. Set UPDATE_GOLDEN=1 to rewrite the
expected files, then review the diff before committing.
"""

import io
import os
import shlex
from pathlib import Path

import pytest

from physic.cli import main

TESTS = Path(__file__).parent
PHASE_EMIT = {"lexer": "tokens", "parser": "ast", "semantic": "typed-ast", "typo": "typed-ast", "tac": "tac",
              "opt": "opt-tac", "codegen": "asm"}

CASES = sorted(p for phase in PHASE_EMIT for p in (TESTS / phase).glob("*.phc"))


def run(path, emit):
    first = path.read_text(encoding="utf-8").splitlines()[0]
    extra = shlex.split(first.split("args:", 1)[1]) if first.startswith("// args:") else []
    out, err = io.StringIO(), io.StringIO()
    code = main([str(path), f"--emit={emit}", *extra], out, err)
    # diagnostics name the file as given; show it relative to the repo so the files match on every machine
    text = (out.getvalue() + err.getvalue()).replace(str(path), path.relative_to(TESTS.parent).as_posix())
    return text + (f"[exit {code}]\n" if code else "")


@pytest.mark.parametrize("path", CASES, ids=lambda p: f"{p.parent.name}/{p.stem}")
def test_golden(path):
    actual = run(path, PHASE_EMIT[path.parent.name])
    expected_path = path.with_suffix(".expected")
    if os.environ.get("UPDATE_GOLDEN"):
        expected_path.write_text(actual, encoding="utf-8", newline="\n")
    assert actual == expected_path.read_text(encoding="utf-8")
