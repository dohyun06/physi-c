"""Symbol table: a stack of block scopes, innermost last."""

from dataclasses import dataclass
from typing import Optional

from ..errors import CompileError


@dataclass(eq=False)   # hashed by identity: a shadowing declaration is a different symbol
class Symbol:
    name: str
    type: object                 # INT or QuantityType (element type for arrays)
    array_size: Optional[int]    # None for scalars
    decl: object                 # declaring AST node, for positions


class SymbolTable:
    def __init__(self):
        self.scopes = [{}]

    def push(self):
        self.scopes.append({})

    def pop(self):
        self.scopes.pop()

    def declare(self, sym):
        scope = self.scopes[-1]
        if sym.name in scope:
            d = sym.decl
            raise CompileError("SEM002", f"'{sym.name}' is already declared in this scope", d.line, d.col,
                               d.end_col - d.col)
        scope[sym.name] = sym

    def lookup(self, name):
        # Inner scopes shadow outer ones, so search from the innermost outward.
        for scope in reversed(self.scopes):
            if name in scope:
                return scope[name]
        return None

    def visible(self):
        """All names visible here (inner shadows outer); the typo fixer draws candidates from this."""
        out = {}
        for scope in self.scopes:
            out.update(scope)
        return out
