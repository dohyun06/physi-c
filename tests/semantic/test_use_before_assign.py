"""SEM016: a scalar read before it certainly holds a value is warned about (definite assignment)."""

import pytest

from physic.errors import CompileError
from physic.lexer_parser import parse
from physic.semantic.checker import check
from physic.semantic.typo import rank


def warned(body):
    """Names warned about, in order, for `body` inside main."""
    _, warnings = check(parse("int main() {\n" + body + "\n}\n"))
    assert all(w.code == "SEM016" for w in warnings)
    return [w.message.split("'")[1] for w in warnings]


@pytest.mark.parametrize("body, expected", [
    # straight line
    ("int a; print(a);", ["a"]),
    ("int a = 1; print(a);", []),
    ("int a; a = 3; print(a);", []),
    ("int a; a = a + 1;", ["a"]),                         # the value is read before the target is written
    ("[m] d; [km] k = d;", ["d"]),
    ("int a; int b = a * a;", ["a"]),                     # one warning per variable, not per read
    ("int a; return a;", ["a"]),
    # if / else
    ("int a; int c = 1; if (c) a = 1; else a = 2; print(a);", []),
    ("int a; int c = 1; if (c) a = 1; print(a);", ["a"]),
    ("int a; int c = 1; if (c) a = 1; else c = 2; print(a);", ["a"]),
    ("int a; int c = 1; if (c) { if (c) a = 1; else a = 2; } else a = 3; print(a);", []),
    ("int a; int c = 1; if (c) a = 1; else { if (c) a = 2; } print(a);", ["a"]),
    ("int a; int c = 1; if (c) a = 1; else return 0; print(a);", []),   # else never reaches the read
    ("int a; int c = 1; if (c) return 0; else a = 1; print(a);", []),
    ("int a; int c = 1; if (c) print(a); else print(a);", ["a", "a"]),  # once per path
    # conditions read too
    ("int a; if (a) print(1);", ["a"]),
    ("int a; while (a < 3) a = 1;", ["a"]),
    # while: the body may run zero times
    ("int a; int i = 0; while (i < 3) { a = 1; i = i + 1; } print(a);", ["a"]),
    ("int a = 0; int i = 0; while (i < 3) { a = a + 1; i = i + 1; } print(a);", []),
    ("int i = 0; while (i < 3) { int x; print(x); x = 1; i = i + 1; }", ["x"]),  # fresh every iteration
    ("int i = 0; while (i < 3) { int x; x = i; print(x); i = i + 1; }", []),
    ("int i = 0; while (1) { int x; x = 1; print(x); return 0; }", []),
    # blocks and shadowing
    ("int a; { a = 1; } print(a);", []),
    ("int a = 1; { int a; print(a); }", ["a"]),              # the inner a is a different variable
    ("int a; { int a = 1; print(a); } print(a);", ["a"]),    # only the outer read warns
    # after return nothing runs
    ("int a; return 0; print(a);", []),
    # arrays are zero-filled, never warned; the index is an ordinary read
    ("int xs[3]; print(xs[0]);", []),
    ("int xs[3]; int i; xs[i] = 1;", ["i"]),
    ("int xs[3]; int i; print(xs[i]);", ["i"]),
    ("[m] ys[2]; ys[1] = 1.0; [m] d = ys[0];", []),
    # writes only: declaring without reading is fine
    ("int a; int b; a = 1; b = 2;", []),
    # the spec's own tricky case must still compile
    ("[J] e; [N*m] tq; e = tq;", ["tq"]),
])
def test_use_before_assign(body, expected):
    assert warned(body) == expected


def test_warning_position_and_severity():
    _, warnings = check(parse("int main() {\n    int a;\n    print(a);\n}\n"))
    assert warnings[0].format("x.phc") == "x.phc:3:11: warning[SEM016]: 'a' may be used before it is assigned a value"


def test_typo_candidates_are_unaffected():
    # a warning never makes a typo candidate a mismatch: the unassigned abc fits as well as abd
    source = "int main() {\n    int abc;\n    int abd = 1;\n    print(abx);\n}\n"
    with pytest.raises(CompileError) as e:
        check(parse(source))
    options = rank(parse(source), [], e.value)
    assert {o.text for o in options if o.reason is None} == {"abc", "abd"}
