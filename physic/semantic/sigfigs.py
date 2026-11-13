"""Significant-figure analysis: annotates every decimal expression with a symbolic `sf`.

sf is a significant-figure COUNT. Exact values (ints, unit-conversion factors) have count
EXACT = infinity, so min() ignores them. The value is symbolic because it depends on runtime
variables: `d / t` gets min(d_sf, t_sf), where d_sf is d's auxiliary variable (made by TAC, M5).
Constant folding of these expressions is left to the optimizer (M8).
"""

from dataclasses import dataclass

from .. import ast_nodes as A
from ..decimal_lit import int_literal_sigfigs
from ..errors import CompileError
from .checker import INT, NUMBER


class _Exact:
    def __str__(self):
        return "exact"

    __repr__ = __str__


EXACT = _Exact()


@dataclass(frozen=True)
class Const:
    n: int

    def __str__(self):
        return str(self.n)


@dataclass(frozen=True)
class Var:
    name: str        # 'd', or 'xs[]' for any element of array xs

    def __str__(self):
        base, bracket, _ = self.name.partition("[")
        return f"{base}_sf" + ("[]" if bracket else "")


@dataclass(frozen=True)
class Min:
    args: tuple

    def __str__(self):
        return "min(" + ", ".join(map(str, self.args)) + ")"


@dataclass(frozen=True)
class AddRule:
    """+ and -: the result keeps the highest last-significant digit of the operands, which depends
    on their VALUES (lsd = msd - count + 1), so it is a runtime helper. Never folded here, even
    with an EXACT or Const side: the operand magnitudes are still needed to turn it into a count."""
    left: object
    right: object

    def __str__(self):
        return f"sf_add({self.left}, {self.right})"


def sf_min(*args):
    """Min with flattening: drop EXACT, fold all Consts into one, unwrap a single argument."""
    flat = []
    for a in args:
        flat.extend(a.args if isinstance(a, Min) else [a])
    consts = [a.n for a in flat if isinstance(a, Const)]
    rest = [a for a in flat if a is not EXACT and not isinstance(a, Const)]
    if consts:
        rest.append(Const(min(consts)))
    if not rest:
        return EXACT
    return rest[0] if len(rest) == 1 else Min(tuple(rest))


def _is_decimal(e):
    return e.ty is NUMBER or (e.ty is not None and e.ty is not INT)


class SigFigs:
    def __init__(self, warn):
        self.warn = warn
        self.warnings = []

    def stmt(self, s):
        if isinstance(s, A.Block):
            for x in s.stmts:
                self.stmt(x)
        elif isinstance(s, A.VarDecl):
            if s.init is not None:
                self.expr(s.init)
        elif isinstance(s, A.Assign):
            # the target is written, not read: only its index expression is analyzed
            if isinstance(s.target, A.Index):
                self.expr(s.target.index)
            self.expr(s.value)
        elif isinstance(s, A.If):
            self.expr(s.cond)
            self.stmt(s.then)
            if s.else_ is not None:
                self.stmt(s.else_)
        elif isinstance(s, A.While):
            self.expr(s.cond)
            self.stmt(s.body)
        elif isinstance(s, (A.Print, A.Return)):
            if s.value is not None:
                self.expr(s.value)
        # ArrayDecl: nothing to analyze

    def expr(self, e):
        """Set e.sf on decimal nodes and return the sf (EXACT for int expressions)."""
        for child in (getattr(e, f, None) for f in ("left", "right", "operand", "expr", "index")):
            if isinstance(child, A.Node):
                self.expr(child)
        if not _is_decimal(e):
            return EXACT
        e.sf = self._rule(e)
        return e.sf

    def _rule(self, e):
        if isinstance(e, A.DecLit):
            return Const(e.sigfigs)
        if isinstance(e, A.IntLit):
            # an int literal that took a unit from context ([m] h = 100;)
            n, ambiguous = int_literal_sigfigs(e.value)
            if ambiguous and self.warn:
                self.warnings.append(CompileError(
                    "Warning", f"ambiguous significant figures in '{e.value}'; write '{e.value}.' or "
                    f"'{_sci(e.value)}' to state them",
                    e.line, e.col, e.end_col - e.col))
            return Const(n)
        if isinstance(e, A.Name):
            return Var(e.id)
        if isinstance(e, A.Index):
            return Var(e.base.id + "[]")
        if isinstance(e, A.Neg):
            return _sf(e.operand)
        if isinstance(e, A.Convert):
            return _sf(e.expr)    # the factor is exact, so the count is unchanged
        if e.op in ("*", "/"):
            return sf_min(_sf(e.left), _sf(e.right))
        return AddRule(_sf(e.left), _sf(e.right))


def _sf(e):
    return e.sf if e.sf is not None else EXACT


def _sci(value):
    """100 -> '1.00e2': the same digits written so that every one is significant."""
    s = str(abs(value))
    return ("-" if value < 0 else "") + (s[0] + "." + s[1:] if len(s) > 1 else s) + f"e{len(s) - 1}"


def annotate(program, warn=True):
    """Annotate in place. Returns the warnings (ambiguous int literals, only if warn)."""
    p = SigFigs(warn)
    for f in program.funcs:
        p.stmt(f.body)
    return p.warnings
