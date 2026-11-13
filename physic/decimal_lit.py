"""Decimal literal text -> exact (coef, exp) and its significant-figure count.

Significant figures depend on how a number was written (100.0 vs 100), so they are decided
from the source text, never from a float.
"""

from .errors import CompileError

INT64_MAX = 2**63 - 1


def parse_decimal(text, line=0, col=0):
    """'9.80' -> (980, -2, 3): value = coef * 10**exp, sigfigs = significant digit count."""
    mant, _, e = text.lower().partition("e")
    whole, _, frac = mant.partition(".")
    # Keep ALL written digits (trailing zeros too), so the last written digit sits at 10**exp:
    # 9.80 -> digits '980', two digits after the point -> exp = -2.
    digits = whole + frac
    # length check first: int() refuses huge digit strings (Python's int_max_str_digits)
    if len(digits.lstrip("0")) > 19 or int(digits) > INT64_MAX:
        raise CompileError("LexError", "decimal literal has too many digits (coefficient must fit in 64 bits)",
                           line, col, len(text))
    coef = int(digits)
    exp = int(e or 0) - len(frac)
    # Leading zeros only place the point (0.050 -> '50'); every other written digit counts.
    # Zero itself ('0.0') has 1 significant figure by convention.
    sigfigs = len(digits.lstrip("0")) or 1
    return coef, exp, sigfigs


def int_literal_sigfigs(value):
    """Sig figs of an int literal used as a quantity -> (sigfigs, ambiguous).
    Trailing zeros are not significant (100 -> 1), and then the writer's intent is ambiguous."""
    s = str(abs(value))
    kept = s.rstrip("0")
    return len(kept) or 1, value != 0 and len(kept) < len(s)
