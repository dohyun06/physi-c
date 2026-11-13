"""Every failure mode of the driver exits with 1 and one clear `Error: ...` line, never a traceback.
No temp files: missing paths, the tests directory itself, a committed non-UTF-8 fixture, and monkeypatching."""

import io
from pathlib import Path

import pytest

from physic import cli, toolchain
from physic.cli import build_arg_parser, main, run_source

HERE = Path(__file__).parent
EXAMPLE = str(HERE.parent.parent / "examples" / "example.phc")


def run_main(*argv):
    out, err = io.StringIO(), io.StringIO()
    code = main(list(argv), out, err, io.StringIO())
    return code, out.getvalue(), err.getvalue()


def test_missing_file():
    path = str(HERE / "no_such_file.phc")
    assert run_main(path) == (1, "", f"Error: cannot read '{path}': no such file or directory\n")


def test_directory_as_input():
    assert run_main(str(HERE)) == (1, "", f"Error: cannot read '{HERE}': is a directory\n")


def test_unreadable_file(monkeypatch):
    def denied(*_, **__):
        raise PermissionError(13, "Permission denied")
    monkeypatch.setattr(cli, "open", denied, raising=False)
    assert run_main(EXAMPLE) == (1, "", f"Error: cannot read '{EXAMPLE}': permission denied\n")


def test_non_utf8_file():
    path = str(HERE / "not_utf8.bin")
    code, out, err = run_main(path, "--emit=tokens")
    assert (code, out) == (1, "")
    assert err == f"Error: cannot read '{path}': not a UTF-8 text file (invalid byte at offset 35)\n"


def test_empty_file():
    args = build_arg_parser().parse_args(["empty.phc", "--emit=ast"])
    err = io.StringIO()
    assert run_source("", args, io.StringIO(), err) == 1
    assert err.getvalue() == "SyntaxError(line 1, col 1): unexpected end of input\n"


def test_output_directory_cannot_be_created(monkeypatch):
    monkeypatch.setattr(toolchain, "_native", lambda: True)   # get past the toolchain check on any machine
    code, _, err = run_main(EXAMPLE, "-o", "README.md/out/example")   # a file sits where a directory must be
    assert code == 1 and err == "Error: cannot write 'README.md/out/example': not a directory\n"


def test_toolchain_missing(monkeypatch):
    monkeypatch.setattr(toolchain, "_native", lambda: False)
    monkeypatch.setattr(toolchain.shutil, "which", lambda _: None)
    code, _, err = run_main(EXAMPLE, "-o", str(HERE / "never" / "example"))
    assert code == 1 and err == f"Error: {toolchain.NO_TOOLCHAIN}\n"
    assert not (HERE / "never").exists()   # failed before writing anything


@pytest.mark.parametrize("flags", [["--emit=asm"], ["--emit=tac", "-O0"]])
def test_errors_have_position_and_caret(flags):
    args = build_arg_parser().parse_args(["x.phc", *flags])
    err = io.StringIO()
    assert run_source("int main() {\n    [m] d = 1.0 + x;\n}\n", args, io.StringIO(), err, io.StringIO()) == 1
    assert err.getvalue().splitlines() == [
        "NameError(line 2, col 19): 'x' is not declared",
        "   2 |     [m] d = 1.0 + x;",
        "     |                   ^",
    ]
