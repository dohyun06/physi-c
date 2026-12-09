"""Unit table, unit-expression evaluation, and the QuantityType used by the checker."""

from dataclasses import dataclass
from fractions import Fraction

from . import ast_nodes as A
from .errors import CompileError, TypoSite

# Dimension vector order: (m, kg, s, A, K, mol, cd)
BASE_NAMES = ("m", "kg", "s", "A", "K", "mol", "cd")


def _dim(**exps):
    return tuple(exps.get(n, 0) for n in BASE_NAMES)


# symbol -> (dimension, scale relative to SI). The SI mass unit is kg, so g has scale 1/1000.
UNITS = {
    "m": (_dim(m=1), Fraction(1)),
    "g": (_dim(kg=1), Fraction(1, 1000)),
    "s": (_dim(s=1), Fraction(1)),
    "A": (_dim(A=1), Fraction(1)),
    "K": (_dim(K=1), Fraction(1)),
    "mol": (_dim(mol=1), Fraction(1)),
    "cd": (_dim(cd=1), Fraction(1)),
    "N": (_dim(m=1, kg=1, s=-2), Fraction(1)),
    "J": (_dim(m=2, kg=1, s=-2), Fraction(1)),
    "W": (_dim(m=2, kg=1, s=-3), Fraction(1)),
    "Pa": (_dim(m=-1, kg=1, s=-2), Fraction(1)),
    "Hz": (_dim(s=-1), Fraction(1)),
    "C": (_dim(s=1, A=1), Fraction(1)),
    "V": (_dim(m=2, kg=1, s=-3, A=-1), Fraction(1)),
    "min": (_dim(s=1), Fraction(60)),
    "h": (_dim(s=1), Fraction(3600)),
}

PREFIXES = {
    "G": Fraction(10**9), "M": Fraction(10**6), "k": Fraction(10**3), "c": Fraction(1, 100),
    "m": Fraction(1, 1000), "u": Fraction(1, 10**6), "n": Fraction(1, 10**9),
}


def split_symbol(sym):
    """'km' -> ('k', 'm'). The whole symbol is tried first, so 'm' is metre and 'min' is minute
    rather than milli-inch. Returns None for an unknown symbol."""
    if sym in UNITS:
        return ("", sym)
    if len(sym) > 1 and sym[0] in PREFIXES and sym[1:] in UNITS:
        return (sym[0], sym[1:])
    return None


@dataclass(frozen=True)
class QuantityType:
    """dimension: exponents of SI base units, used for checking.
    scale:     exact factor to SI (km/h = 1000/3600), used for conversions.
    display:   ((prefix, unit, exp), ...) as written, used only for printing."""

    dimension: tuple
    scale: Fraction
    display: tuple = ()

    @staticmethod
    def from_symbol(prefix, unit):
        dim, scale = UNITS[unit]
        return QuantityType(dim, scale * PREFIXES.get(prefix, 1), ((prefix, unit, 1),))

    # Multiplication adds dimension exponents and multiplies scales; display terms are merged.
    def __mul__(self, other):
        return QuantityType(tuple(a + b for a, b in zip(self.dimension, other.dimension)),
                            self.scale * other.scale, _merge(self.display + other.display))

    def __truediv__(self, other):
        return self * other ** -1

    def __pow__(self, n):
        return QuantityType(tuple(a * n for a in self.dimension), self.scale ** n,
                            _merge(tuple((p, u, e * n) for p, u, e in self.display)))

    def same_dimension(self, other):
        return self.dimension == other.dimension

    def __str__(self):
        return format_display(self.display)

    def __repr__(self):
        dim = ",".join(map(str, self.dimension))
        return f"QuantityType(dimension=({dim}), scale={self.scale}, display='{self}')"


DIMENSIONLESS = QuantityType((0,) * 7, Fraction(1), ())


def _merge(terms):
    """Combine repeated (prefix, unit) terms and drop zero exponents: m*s/s -> m."""
    out = {}
    for p, u, e in terms:
        out[(p, u)] = out.get((p, u), 0) + e
    return tuple((p, u, e) for (p, u), e in out.items() if e != 0)


def format_display(display):
    """((k,m,1),(,h,-1)) -> 'km/h'; numerator terms first, then '/' and the denominator."""
    def term(p, u, e):
        return f"{p}{u}" + (f"^{e}" if e != 1 else "")
    num = [term(p, u, e) for p, u, e in display if e > 0]
    den = [term(p, u, -e) for p, u, e in display if e < 0]
    if not num and not den:
        return "1"
    text = "*".join(num) or "1"
    if den:
        text += "/" + (den[0] if len(den) == 1 else "(" + "*".join(den) + ")")
    return text


def eval_unit(node):
    """Unit-expression AST -> QuantityType. Raises UnitError for unknown symbols."""
    if isinstance(node, A.UnitOne):
        return DIMENSIONLESS
    if isinstance(node, A.UnitSym):
        parts = split_symbol(node.symbol)
        if parts is None:
            e = CompileError("UNIT005", f"unknown unit '{node.symbol}'", node.line, node.col, len(node.symbol))
            e.typo = TypoSite("unit", node.line, node.col, node.symbol)
            raise e
        return QuantityType.from_symbol(*parts)
    if isinstance(node, A.UnitPow):
        base = eval_unit(node.base)   # first, so errors come in source order: [(m^10)^11] reports the 10
        if abs(node.exp) > MAX_UNIT_POW:
            # km^99999 would make an astronomically large exact scale
            text, line, col, length = node.exp_src
            raise CompileError("UNIT007", f"unit exponent must be at most {MAX_UNIT_POW}, found '{text}'",
                               line, col, length)
        return _bounded(base ** node.exp, node)
    if isinstance(node, A.UnitBin):
        left, right = eval_unit(node.left), eval_unit(node.right)
        return _bounded(left * right if node.op == "*" else left / right, node)
    raise TypeError(node)


MAX_UNIT_POW = 9
MAX_SCALE_BITS = 1024   # far past any int64 conversion factor; nested powers like ((km^9)^9)^9 explode otherwise


def _bounded(q, node):
    if max(q.scale.numerator.bit_length(), q.scale.denominator.bit_length()) > MAX_SCALE_BITS:
        raise CompileError("UNIT006", "unit scale is too large", node.line, node.col,
                           max(node.end_col - node.col, 1))
    return q
