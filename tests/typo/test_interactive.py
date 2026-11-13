import io
from pathlib import Path

import pytest

from physic.cli import main
from physic.semantic.typo import edit_distance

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
    assert code == 1 and out == ""
    assert err.endswith("Compilation aborted by user\n")


def test_invalid_input_reprompts():
    code, out, err = run("abc\n9\n1\n")
    assert code == 0 and err.count("> ") == 3
    assert "Name id='velocity' : m/s" in out


def test_eof_aborts():
    code, _, err = run("")
    assert code == 1 and "Compilation aborted by user" in err


def test_pick_mismatch_reports_its_error():
    code, _, err = run("2\n")
    assert code == 1 and "UnitError(line 6, col 5): cannot assign m*s to m" in err


def test_superscript_digit_reprompts_instead_of_crashing():
    # '²'.isdigit() is True but int('²') raises
    code, _, err = run("²\n1\n")
    assert code == 0 and err.count("> ") == 2


def _repeated_typo(tmp_path, n):
    src = tmp_path / "many.phc"
    src.write_text("int main() {\n    int velocity = 1;\n" + "    print(velocty);\n" * n + "    return 0;\n}\n")
    out, err = io.StringIO(), io.StringIO()
    return main([str(src), "--emit=typed-ast", "--auto-fix"], out, err), err.getvalue()


def test_twenty_fixes_are_allowed(tmp_path):
    code, err = _repeated_typo(tmp_path, 20)
    assert code == 0 and err.count("auto-fix:") == 20


def test_twenty_one_fixes_give_up(tmp_path):
    code, err = _repeated_typo(tmp_path, 21)
    assert code == 1 and "gave up after 20 typo fixes" in err
