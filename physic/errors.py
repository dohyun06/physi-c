"""Diagnostics shared by every phase: kind, message, and a source position."""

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
    """kind is one of LexError, SyntaxError, UnitError, NameError, TypeError, Warning."""

    def __init__(self, kind, message, line=0, col=0, length=1):
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.line = line
        self.col = col
        self.length = max(length, 1)

    def format(self, source):
        """Render as: header, the offending source line, and a ^^^ marker under the span."""
        if not self.line:
            return f"{self.kind}: {self.message}"
        header = f"{self.kind}(line {self.line}, col {self.col}): {self.message}"
        lines = source.splitlines()
        if self.line > len(lines):
            return header
        text = lines[self.line - 1].expandtabs(1)
        gutter = f"{self.line:>4} | "
        marker = " " * (len(gutter) - 2) + "| " + " " * (self.col - 1) + "^" * self.length
        return f"{header}\n{gutter}{text}\n{marker}"
