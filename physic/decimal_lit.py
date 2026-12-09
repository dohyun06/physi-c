"""Decimal literal text -> exact (coef, exp) and its significant-figure count.

Significant figures depend on how a number was written (100.0 vs 100), so they are decided
from the source text, never from a float.
"""

INT64_MAX = 2**63 - 1
MAX_EXP = 999   # |exponent| of a literal; far beyond physics, and keeps Python's Decimal (the oracle) in range


def parse_decimal(text):
    """'9.80' -> (980, -2, 3): value = coef * 10**exp, sigfigs = significant digit count.
    Never raises: an out-of-range coef or exp is left for the checker to reject (it holds the node's position)."""
    mant, _, e = text.lower().partition("e")
    whole, _, frac = mant.partition(".")
    # Keep ALL written digits (trailing zeros too), so the last written digit sits at 10**exp:
    # 9.80 -> digits '980', two digits after the point -> exp = -2.
    digits = whole + frac
    # over 19 significant digits is already past INT64_MAX, and int() refuses huge digit strings
    # (Python's int_max_str_digits); lstrip: 5000 leading zeros would still trip int()
    kept = digits.lstrip("0")
    coef = int(kept or "0") if len(kept) <= 19 else 2**64
    e_digits = e.lstrip("+-").lstrip("0")
    e_val = int(e_digits or "0") if len(e_digits) <= 6 else 10**7   # a 5000-digit exponent must not reach int()
    exp = (-e_val if e.startswith("-") else e_val) - len(frac)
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
