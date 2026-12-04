import io
from pathlib import Path

import pytest

from physic.cli import build_arg_parser, compile_source, main
from physic.errors import CompileError
from physic.semantic.typo import Stop, edit_distance

VELOCTY = Path(__file__).parent / "velocty_no_interactive.phc"


@pytest.mark.parametrize("a, b, d", [
    ("velocty", "velocity", 1), ("velocty", "velocity2", 2), ("kitten", "sitting", 3),
    ("", "abc", 3), ("same", "same", 0),
])
def test_edit_distance(a, b, d):
    assert edit_distance(a, b) == d == edit_distance(b, a)


class TTY(io.StringIO):
    def isatty(self):
        return True


def run(user_input):
    out, err = io.StringIO(), io.StringIO()
    code = main([str(VELOCTY), "--emit=typed-ast"], out, err, stdin=TTY(user_input))
    return code, out.getvalue(), err.getvalue()


def test_pick_first():
    code, out, err = run("1\n")
    assert code == 0
    assert "[0] cancel compilation" in err and err.count("> ") == 1
    assert "Name id='velocity' : m/s" in out


def test_cancel():
    code, out, err = run("0\n")
    assert code == 2 and out == ""
    assert err.endswith("physic: error[DRV005]: compilation aborted by user\n")


def test_invalid_input_reprompts():
    code, out, err = run("abc\n9\n1\n")
    assert code == 0 and err.count("> ") == 3
    assert "Name id='velocity' : m/s" in out


def test_eof_aborts():
    code, _, err = run("")
    assert code == 2 and "physic: error[DRV005]: compilation aborted by user" in err


def test_pick_mismatch_reports_its_error():
    code, _, err = run("2\n")
    assert code == 2 and ":6:5: error[UNIT004]: cannot assign m*s to m" in err


def test_superscript_digit_reprompts_instead_of_crashing():
    # '²'.isdigit() is True but int('²') raises
    code, _, err = run("²\n1\n")
    assert code == 0 and err.count("> ") == 2


def _repeated_typo(n):
    # compiled from a string, not a temp file, so the suite also runs in Codex's read-only sandbox
    source = "int main() {\n    int velocity = 1;\n" + "    print(velocty);\n" * n + "    return 0;\n}\n"
    args = build_arg_parser().parse_args(["-", "--emit=typed-ast", "--auto-fix"])
    out, err = io.StringIO(), io.StringIO()
    try:
        code = compile_source(source, args, out, err)
    except (CompileError, Stop) as e:
        if isinstance(e, CompileError):
            print(e.format("-"), file=err)
        code = 2
    return code, err.getvalue()


def test_twenty_fixes_are_allowed():
    code, err = _repeated_typo(20)
    assert code == 0 and err.count("auto-fix:") == 20


def test_twenty_one_fixes_give_up():
    code, err = _repeated_typo(21)
    assert code == 2 and "-: error[SEM012]: gave up after 20 typo fixes" in err
