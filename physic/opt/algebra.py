"""Algebraic simplification (int only): x+0, 0+x, x-0, x*1, 1*x, x/1 -> x; x*0, 0*x -> 0.

Operands are names or constants, so dropping one never drops a side effect. dec is left alone:
the runtime rounds every result to --precision, so x*1 or x+0 rounds an x that has more digits
than the precision (a literal or itod value) and is not always x.
"""

from ..ir import tac as T

ZERO, ONE = T.IntConst(0), T.IntConst(1)


def simplify(ins):
    if not isinstance(ins, T.Bin) or ins.kind != "int":
        return ins
    a, b, op = ins.a, ins.b, ins.op
    if (op in "+-" and b == ZERO) or (op in "*/" and b == ONE):
        return T.Copy(ins.dst, a)
    if (op == "+" and a == ZERO) or (op == "*" and a == ONE):
        return T.Copy(ins.dst, b)
    if op == "*" and ZERO in (a, b):
        return T.Copy(ins.dst, ZERO)
    return ins


def run(func):
    return T.TacFunction(func.name, func.vars, [simplify(i) for i in func.code])
