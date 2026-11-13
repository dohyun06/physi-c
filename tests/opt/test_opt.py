"""Spec completion check and the -O0/-O1 statistics script."""

import io
from pathlib import Path

from physic.cli import main
from physic.opt import stats

EXAMPLE = Path(__file__).parent / "example_on.phc"


def test_spec_example_has_no_sf_code():
    out = io.StringIO()
    assert main([str(EXAMPLE), "--emit=opt-tac"], out, io.StringIO()) == 0
    text = out.getvalue()
    assert 'print 10.204081632653 sf=3 "m/s"' in text and 'print 2600.0 sf=2 "m"' in text
    assert "_sf" not in text and "min" not in text and "sf_add" not in text


def test_asm_count_skips_labels_directives_comments():
    asm = "        .text\nmain:\n        # x = 1\n        movq $1, %rax\n1:\n\n        ret\n.Lstr0:\n"
    assert stats.asm_count(asm) == 2


def test_stats_example():
    (tac0, asm0, steps0), (tac1, asm1, steps1) = stats.measure(EXAMPLE)
    assert (tac0, steps0) == (29, 46) and tac1 < tac0 and asm1 < asm0 and steps1 < steps0
