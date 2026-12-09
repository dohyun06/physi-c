"""docs/errors.md is complete and honest: every listed code is produced by its example, and every code
in physic/ is listed. Examples are compiled from strings (no temp files)."""

import io
import re
from pathlib import Path

import pytest

from physic import toolchain
from physic.cli import build_arg_parser, main, run_source
from physic.errors import WARNINGS

ROOT = Path(__file__).parent.parent
DOC = (ROOT / "docs" / "errors.md").read_text(encoding="utf-8")
ROWS = dict(re.findall(r"^\| ([A-Z]+\d{3}) \|[^|]*\|[^|]*\| (.*) \|$", DOC, re.M))
CODE = re.compile(r"\b(?:LEX|SYN|UNIT|SEM|SF|DRV)\d{3}\b")
EXAMPLE = str(ROOT / "examples" / "example.phc")
TYPO = "int main() {\n    int velocity = 1;\n    print(velocty);\n    return 0;\n}\n"


class TTY(io.StringIO):
    def isatty(self):
        return True


def compile_text(source, *flags, stdin=None):
    args = build_arg_parser().parse_args(["doc.phc", "--emit=asm", *flags])
    err = io.StringIO()
    code = run_source(source, args, io.StringIO(), err, stdin or io.StringIO())
    return code, err.getvalue()


def run_main(*argv):
    err = io.StringIO()
    return main(list(argv), io.StringIO(), err, io.StringIO()), err.getvalue()


def _no_toolchain(monkeypatch):
    monkeypatch.setattr(toolchain, "_native", lambda: False)
    monkeypatch.setattr(toolchain.shutil, "which", lambda _: None)
    return run_main(EXAMPLE, "-o", str(ROOT / "build" / "never" / "x"))


def _cannot_write(monkeypatch):
    monkeypatch.setattr(toolchain, "_native", lambda: True)   # past the toolchain check on any machine
    return run_main(EXAMPLE, "-o", str(ROOT / "README.md" / "out" / "x"))


# codes whose trigger is not a short program body
SPECIAL = {
    "SYN004": lambda _: compile_text("  // only a comment\n"),
    "SYN005": lambda _: compile_text("int main() { int a = " + "-" * 5000 + "1; return 0; }"),
    "SEM012": lambda _: compile_text(TYPO.replace("print(velocty);", "print(velocty); " * 21), "--auto-fix"),
    "DRV001": lambda _: run_main(str(ROOT / "no_such_file.phc")),
    "DRV002": lambda _: run_main(EXAMPLE, "--precision=0"),
    "DRV003": _cannot_write,
    "DRV004": _no_toolchain,
    "DRV005": lambda _: compile_text(TYPO, stdin=TTY("0\n")),
}


def test_table_is_parsed():
    assert len(ROWS) >= 30 and SPECIAL.keys() <= ROWS.keys()


@pytest.mark.parametrize("code", sorted(ROWS))
def test_documented_code_is_reachable(code, monkeypatch):
    if code in SPECIAL:
        exit_code, err = SPECIAL[code](monkeypatch)
    else:
        body = re.search(r"`([^`]*)`", ROWS[code]).group(1)
        full = body.startswith("int ") and "()" in body
        exit_code, err = compile_text(body if full else f"int main() {{\n    {body}\n    return 0;\n}}\n",
                                      "--no-interactive")
    severity = "warning" if code.startswith("SF") or code in WARNINGS else "error"
    assert f"{severity}[{code}]: " in err
    assert exit_code == (0 if severity == "warning" else 2)


def test_every_code_in_source_is_documented():
    in_source = {c for p in (ROOT / "physic").rglob("*.py") for c in CODE.findall(p.read_text(encoding="utf-8"))}
    assert in_source == set(ROWS)

