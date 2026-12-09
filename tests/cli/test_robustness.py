"""What run.sh does with hostile input: every bad file exits 2 with one coded error line, never 1 or a traceback.
Sources are strings or committed fixtures (no temp files)."""

import io
import re
from pathlib import Path

import pytest

from physic import lexer_parser
from physic.cli import build_arg_parser, main, run_source

HERE = Path(__file__).parent
FIRST_LINE = re.compile(r"^(.*:\d+:\d+|.*): error\[[A-Z]+\d{3}\]: ")

BAD = {
    "empty": "",
    "whitespace": " \n\t\r\n  \n",
    "comment_only": "// nothing here\n/* still nothing */\n",
    "random_unicode": "Ω≈ç√∫˜µ≤≥÷ 日本語 🙂  ​",
    "nul_and_controls": "int main() {\x00\x07\x1b[31m}",
    "huge_line": "a" * 1_000_000,
    "huge_number_line": "int main() { print(" + "9" * 100_000 + "); return 0; }",
}


# a long name or number is still a valid token, and an empty file has no tokens at all (SYN004 is the parser's
# check), so those are rejected from the parser on
CASES = [(n, e) for n in BAD for e in ["tokens", "ast", "typed-ast", "tac"]
         if not (e == "tokens" and n.startswith(("huge", "empty", "whitespace", "comment_only")))]

# a huge number is even a valid AST literal (its range is the checker's job), so it fails from typed-ast on
CASES.remove(("huge_number_line", "ast"))


@pytest.mark.parametrize("name, emit", CASES)
def test_bad_source_exits_2_with_one_coded_line(name, emit):
    args = build_arg_parser().parse_args(["bad.src", f"--emit={emit}"])
    out, err = io.StringIO(), io.StringIO()
    assert run_source(BAD[name], args, out, err, io.StringIO()) == 2
    lines = err.getvalue().splitlines()
    assert out.getvalue() == "" and len(lines) == 1 and FIRST_LINE.match(lines[0]) and len(lines[0]) < 200


@pytest.mark.parametrize("name", ["empty", "whitespace", "comment_only"])
def test_no_code_has_no_tokens(name):
    args = build_arg_parser().parse_args(["bad.src", "--emit=tokens"])
    out, err = io.StringIO(), io.StringIO()
    assert run_source(BAD[name], args, out, err, io.StringIO()) == 0
    assert out.getvalue() == "" and err.getvalue() == ""


@pytest.mark.parametrize("phase", ["lex", "ir"])
def test_binary_garbage_file(phase):
    out, err = io.StringIO(), io.StringIO()
    path = str(HERE / "garbage.src")
    assert main(["--phase", phase, path], out, err, io.StringIO()) == 2
    assert err.getvalue() == (f"physic: error[DRV001]: cannot read '{path}': "
                              "not a UTF-8 text file (invalid byte at offset 4)\n")


def test_internal_error_is_one_line_and_exit_1(monkeypatch):
    def broken(_):
        raise ValueError("boom")
    monkeypatch.setattr(lexer_parser, "parse", broken)
    out, err = io.StringIO(), io.StringIO()
    assert main([str(HERE.parent.parent / "examples" / "example.phc"), "--phase", "parse"], out, err) == 1
    assert err.getvalue() == "internal compiler error: ValueError: boom\n"
