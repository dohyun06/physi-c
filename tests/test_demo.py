"""Every demo/ file gives the exit code the demo script promises: 0 for easy/medium, 2 for error, empty, garbage."""

import io
from pathlib import Path

import pytest

from physic.cli import main

DEMO = sorted(p for p in (Path(__file__).parent.parent / "demo").iterdir() if p.suffix in (".phc", ".src"))


@pytest.mark.parametrize("path", DEMO, ids=lambda p: p.name)
def test_demo_file(path):
    phase, _, level = path.stem.partition("_")
    out, err = io.StringIO(), io.StringIO()
    code = main(["--phase", phase if level else "ir", str(path), "--no-interactive"], out, err, io.StringIO())
    if level in ("easy", "medium"):
        assert (code, err.getvalue()) == (0, "") and out.getvalue()
    else:
        assert code == 2 and out.getvalue() == "" and "error[" in err.getvalue().splitlines()[0]
