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
