"""Diagnostics shared by every phase: a code (docs/errors.md), a message, and a source position."""

from dataclasses import dataclass
from typing import Optional


@dataclass
class TypoSite:
    """Attached to an error as `e.typo` when a misspelling may be the cause (semantic/typo.py)."""
    kind: str                 # "name" or "unit"
    line: int
    col: int
    wrong: str
    candidates: Optional[dict] = None   # kind "name": visible names -> Symbol


class CompileError(Exception):
    """code is LEX/SYN/UNIT/SEM/DRV + 3 digits; SF codes are warnings. Every code is listed in docs/errors.md."""

    def __init__(self, code, message, line=0, col=0, length=1):
        super().__init__(message)
        self.code = code
        self.message = message
        self.line = line
        self.col = col
        self.length = max(length, 1)
        self.hint = None   # optional extra advice, printed as a `hint:` line after the error

    def format(self, filename, source=None):
        """One line `FILE:LINE:COL: error[CODE]: message`; with source (--context) also the line and a ^^^ marker."""
        severity = "warning" if self.code.startswith("SF") else "error"
        where = "physic" if self.code.startswith("DRV") else filename
        if self.line:
            where += f":{self.line}:{self.col}"
        header = f"{where}: {severity}[{self.code}]: {self.message}"
        lines = (source or "").splitlines()
        hint = f"\nhint: {self.hint}" if self.hint else ""
        if not self.line or self.line > len(lines):
            return header + hint
        text = lines[self.line - 1].expandtabs(1)
        gutter = f"{self.line:>4} | "
        marker = " " * (len(gutter) - 2) + "| " + " " * (self.col - 1) + "^" * self.length
        return f"{header}\n{gutter}{text}\n{marker}{hint}"
