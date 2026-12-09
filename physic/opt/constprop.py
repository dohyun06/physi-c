"""Global constant propagation and constant folding over the flow graph.

Lattice per scalar variable: UNDEF (block not reached yet) > constant > NAC (not a constant).
Forward dataflow with a worklist: In[B] = meet of Out[P] over the feasible edges P -> B,
Out[B] = transfer(In[B]); c meet c = c, c meet d = NAC. Global, not per block, because loop
bodies read values defined before the loop (`total` in the spec example is constant inside it).
An edge is feasible only if its block is reached and its ifFalse does not fold the other way,
so a branch on a constant condition does not pollute the code it skips.

Folding evaluates with the interpreter's own arith/negate/sf_add in Context(prec=precision,
ROUND_HALF_EVEN), so a folded value is exactly what the runtime would compute. A division by
zero is never folded: the instruction stays and still fails at run time.
"""

from decimal import ROUND_HALF_EVEN, Context, Decimal

from ..ir import interp
from ..ir import tac as T
from . import cfg

NAC = "NAC"


def const(value, kind):
    """Operand for a computed value, or None when it has no exact operand form."""
    if kind == "int":
        return T.IntConst(value)
    sign, digits, exp = value.as_tuple()
    if not isinstance(exp, int) or (sign and not any(digits)):
        return None     # NaN/Inf, or -0 (the runtime has no -0, the interpreter prints it)
    coef = int("".join(map(str, digits)))
    return T.DecConst(-coef if sign else coef, exp)


def evaluate(ins, ctx):
    """Constant operand for the value ins computes from constant operands, else None."""
    ops = cfg.operands(ins)
    if not all(isinstance(op, (T.IntConst, T.DecConst)) for op in ops) or isinstance(ins, T.Load):
        return None
    vals = [op.value for op in ops]
    try:
        if isinstance(ins, T.Copy):
            return ins.src
        if isinstance(ins, T.Bin):
            c = Context(prec=T.WIDE_PRECISION, rounding=ROUND_HALF_EVEN) if ins.wide else ctx
            return const(interp.arith(c, ins.op, *vals, ins.kind), ins.kind)
        if isinstance(ins, T.Neg):
            return const(interp.negate(ctx, vals[0], ins.kind), ins.kind)
        if isinstance(ins, T.IntToDec):
            return const(Decimal(vals[0]), "dec")
        if isinstance(ins, T.Min):
            return T.IntConst(min(vals))
        if isinstance(ins, T.Call) and ins.func == "sf_add":
            return T.IntConst(interp.sf_add(*vals))
    except (interp.TacRuntimeError, ArithmeticError):
        return None     # division by zero (or a decimal signal): leave it to the runtime
    return None


def _edges(code, b, env):
    """Feasible successors of block b given the environment at its end."""
    last = code[b.end - 1]
    if isinstance(last, T.IfFalse):
        a, c = _lookup(env, last.a), _lookup(env, last.b)
        if not cfg.is_var(a) and not cfg.is_var(c):
            jump = not interp.CMP[last.op](a.value, c.value)
            return [b.succ[0]] if jump else b.succ[1:]
    return b.succ


def _transfer(code, b, env, ctx):
    env = dict(env)
    for ins in code[b.start:b.end]:
        d = cfg.defined(ins)
        if d is not None:
            ins = cfg.map_uses(ins, lambda op: _lookup(env, op))
            env[d] = evaluate(ins, ctx) or NAC
    return env


def _lookup(env, op):
    v = env.get(op, NAC) if cfg.is_var(op) else op
    return op if v == NAC else v


def run(func, precision):
    code, ctx = func.code, Context(prec=precision, rounding=ROUND_HALF_EVEN)
    bs = cfg.blocks(code)
    if not bs:
        return func
    # entry: every scalar starts at its init (dec 0, int init: 0, or 99 for an sf slot), like interp and codegen
    entry = {n: T.DecConst(0, 0) if v.kind == "dec" else T.IntConst(v.init)
             for n, v in func.vars.items() if v.size is None}
    ins_env = {0: entry}
    work = [0]
    while work:
        n = work.pop()
        out = _transfer(code, bs[n], ins_env[n], ctx)
        for s in _edges(code, bs[n], out):
            old = ins_env.get(s)
            new = out if old is None else {k: v if v == old[k] else NAC for k, v in out.items()}
            if new != old:
                ins_env[s] = new
                work.append(s)

    # rewrite reached blocks: constant operands, folded values, folded branches
    new_code = []
    for n, b in enumerate(bs):
        if n not in ins_env:
            new_code += code[b.start:b.end]     # unreachable: DCE removes it
            continue
        env = dict(ins_env[n])
        for ins in code[b.start:b.end]:
            d = cfg.defined(ins)
            ins = cfg.map_uses(ins, lambda op: _lookup(env, op))
            if d is not None:
                value = evaluate(ins, ctx)
                env[d] = value or NAC
                if value is not None:
                    ins = T.Copy(d, value)
            elif isinstance(ins, T.IfFalse) and not cfg.uses(ins):
                if interp.CMP[ins.op](ins.a.value, ins.b.value):
                    continue                    # condition true: fall through
                ins = T.Goto(ins.label)
            new_code.append(ins)
    return T.TacFunction(func.name, func.vars, new_code)
