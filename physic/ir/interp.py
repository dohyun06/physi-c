"""TAC interpreter: the test oracle for later phases (optimizer, codegen).

dec values are Python Decimals in Context(prec=precision, ROUND_HALF_EVEN), so a run can be
checked against the same computation in Python decimal. int values are int64 with C semantics.
"""

import io
import operator
from decimal import ROUND_HALF_EVEN, Context, Decimal

from . import tac as T

INT64 = 2**64
CMP = {"<": operator.lt, ">": operator.gt, "<=": operator.le, ">=": operator.ge,
       "==": operator.eq, "!=": operator.ne}


class TacRuntimeError(Exception):
    pass


def _wrap(n):
    """int64 two's-complement wraparound."""
    n %= INT64
    return n - INT64 if n >= 2**63 else n


def _msd(x):
    # Decimal.adjusted() of a zero is its exponent: 0.0 -> -1, so 0.0 + 1.23 keeps the tenths
    return x.adjusted()


def sf_add(a, a_n, b, b_n, r):
    """Sig figs of r = a ± b: keep the higher last significant digit, lsd(x, n) = msd(x) - n + 1."""
    # an exact operand (count 99) puts no limit on the result; treating 99 as a real count would
    # invent a last digit at msd-98, which wrongly wins against values below ~1e-97
    lsds = [_msd(x) - n + 1 for x, n in ((a, a_n), (b, b_n)) if n < T.SF_EXACT]
    if not lsds:
        return T.SF_EXACT
    return max(1, min(T.SF_EXACT, _msd(r) - max(lsds) + 1))


def format_sigfigs(x, n, precision):
    """x printed with n significant figures (DESIGN §11); the runtime's phc_print_dec_sf matches it."""
    if n >= T.SF_EXACT or x == 0:
        return format(x, "f")       # exact values and zero print like --sigfigs=off
    n = min(n, precision)           # never show digits beyond the computing precision
    r = Context(prec=n, rounding=ROUND_HALF_EVEN).plus(x)     # may carry: 9.96 -> 1.0E+1
    sign, digits, exp = r.as_tuple()
    lsd = r.adjusted() - n + 1
    digits = "".join(map(str, digits)) + "0" * (exp - lsd)    # pad to exactly n digits
    if lsd < 1:
        return format(Decimal(f"{'-' if sign else ''}{digits}E{lsd}"), "f")
    mantissa = digits[0] + ("." + digits[1:] if n > 1 else "")
    return f"{'-' if sign else ''}{mantissa}e{r.adjusted()}"


def arith(ctx, op, a, b, kind):
    """a op b with the runtime's semantics (the optimizer folds constants with this too)."""
    if kind == "int":
        if op == "/":
            if b == 0:
                raise TacRuntimeError("runtime error: integer division by zero")
            q = abs(a) // abs(b)          # C truncates toward zero
            return _wrap(q if (a < 0) == (b < 0) else -q)
        return _wrap({"+": a + b, "-": a - b, "*": a * b}[op])
    if op == "/" and b == 0:
        raise TacRuntimeError("runtime error: decimal division by zero")
    return {"+": ctx.add, "-": ctx.subtract, "*": ctx.multiply, "/": ctx.divide}[op](a, b)


def negate(ctx, a, kind):
    return ctx.minus(a) if kind == "dec" else _wrap(-a)


def _execute(func, precision, sigfigs, out, stats=None):
    ctx = Context(prec=precision, rounding=ROUND_HALF_EVEN)
    env = {}
    for name, v in func.vars.items():
        zero = Decimal(0) if v.kind == "dec" else 0
        env[name] = zero if v.size is None else [v.init if v.kind == "int" else zero] * v.size

    def val(op):
        if isinstance(op, T.IntConst):
            return op.value
        if isinstance(op, T.DecConst):
            return op.value     # exact, like a Python Decimal literal
        return env[op]

    def index(array, op):
        # Python lists accept -1; the oracle must not silently read from the end of the array
        i = val(op)
        if not 0 <= i < len(env[array]):
            raise TacRuntimeError(f"runtime error: index {i} out of bounds for {array}[{len(env[array])}]")
        return i

    labels = {ins.name: i for i, ins in enumerate(func.code) if isinstance(ins, T.Label)}
    pc = steps = 0
    try:
        while pc < len(func.code):
            ins = func.code[pc]
            pc += 1
            steps += not isinstance(ins, T.Label)
            if isinstance(ins, T.Copy):
                env[ins.dst] = val(ins.src)
            elif isinstance(ins, T.Bin):
                env[ins.dst] = arith(ctx, ins.op, val(ins.a), val(ins.b), ins.kind)
            elif isinstance(ins, T.Neg):
                env[ins.dst] = negate(ctx, val(ins.a), ins.kind)
            elif isinstance(ins, T.IntToDec):
                env[ins.dst] = Decimal(val(ins.src))
            elif isinstance(ins, T.Min):
                env[ins.dst] = min(val(ins.a), val(ins.b))
            elif isinstance(ins, T.Call):
                if ins.func != "sf_add":
                    raise TacRuntimeError(f"unknown function {ins.func}")
                env[ins.dst] = sf_add(*map(val, ins.args))
            elif isinstance(ins, T.Load):
                env[ins.dst] = env[ins.array][index(ins.array, ins.index)]
            elif isinstance(ins, T.Store):
                env[ins.array][index(ins.array, ins.index)] = val(ins.src)
            elif isinstance(ins, T.Goto):
                pc = labels[ins.label]
            elif isinstance(ins, T.IfFalse):
                if not CMP[ins.op](val(ins.a), val(ins.b)):
                    pc = labels[ins.label]
            elif isinstance(ins, T.Print):
                if out is None:
                    continue
                v = val(ins.value)
                if ins.kind != "dec":
                    text = str(v)
                elif sigfigs and ins.sf is not None:
                    text = format_sigfigs(v, val(ins.sf), precision)
                else:
                    text = format(v, "f")
                out.write(text + (f" {ins.unit}" if ins.unit else "") + "\n")
            elif isinstance(ins, T.Return):
                break
            # Label: nothing to do
    finally:
        if stats is not None:
            stats["steps"] = steps      # executed instructions, labels excluded (M8 statistics)
    return env


def run(func, precision=14, sigfigs=False):
    """Execute and return the program's stdout."""
    out = io.StringIO()
    _execute(func, precision, sigfigs, out)
    return out.getvalue()


def run_vars(func, precision=14):
    """Execute without printing and return the final variables (sf values included)."""
    return _execute(func, precision, True, None)
