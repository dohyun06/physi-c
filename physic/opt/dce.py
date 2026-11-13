"""Dead code elimination: liveness, unreachable blocks, dead array stores, jump cleanup.

Side effects (never removed for a dead destination): print, return, stores to arrays that are
loaded somewhere, and a "/" whose divisor is not a known nonzero constant (it may fail at run
time). Min, sf_add, loads and the other arithmetic are pure. An out-of-bounds index is undefined
behavior like in C (the compiled code has no bounds check), so dead loads and stores may go.
"""

from ..ir import tac as T
from . import cfg


def live_after(code, bs):
    """live[i] = variables live right after code[i].

    Backward dataflow: In[B] = use[B] | (Out[B] - def[B]), Out[B] = union of In[S] over successors.
    """
    live_in = [set() for _ in bs]
    changed = True
    while changed:
        changed = False
        for n in reversed(range(len(bs))):
            live = set().union(*(live_in[s] for s in bs[n].succ))
            for ins in reversed(code[bs[n].start:bs[n].end]):
                live = _step(ins, live)
            if live != live_in[n]:
                live_in[n], changed = live, True
    after = [set()] * len(code)
    for b in bs:
        live = set().union(*(live_in[s] for s in b.succ))
        for i in reversed(range(b.start, b.end)):
            after[i] = live
            live = _step(code[i], live)
    return after


def _step(ins, live):
    """Live before ins, given live after it."""
    return (live - {cfg.defined(ins)}) | set(cfg.uses(ins))


def has_side_effect(ins, dead_arrays):
    if isinstance(ins, T.Store):
        return ins.array not in dead_arrays
    if isinstance(ins, T.Bin) and ins.op == "/":
        return cfg.is_var(ins.b) or ins.b.value == 0
    return cfg.defined(ins) is None and not isinstance(ins, T.Label)


def run(func):
    code = func.code
    bs = cfg.blocks(code)
    reach = cfg.reachable(bs)
    code = [ins for n, b in enumerate(bs) if n in reach for ins in code[b.start:b.end]]

    # an array that is never loaded is never observed: all its stores are dead
    loaded = {ins.array for ins in code if isinstance(ins, T.Load)}
    dead_arrays = {n for n, v in func.vars.items() if v.size is not None and n not in loaded}

    bs = cfg.blocks(code)
    live = live_after(code, bs)
    code = [ins for i, ins in enumerate(code)
            if has_side_effect(ins, dead_arrays) or isinstance(ins, T.Label)
            or (cfg.defined(ins) in live[i] and not isinstance(ins, T.Store))]

    # jump cleanup: `goto L` / `ifFalse .. goto L` right before `L:`, then labels nobody jumps to
    code = [ins for i, ins in enumerate(code)
            if not (isinstance(ins, (T.Goto, T.IfFalse)) and i + 1 < len(code)
                    and isinstance(code[i + 1], T.Label) and code[i + 1].name == ins.label)]
    targets = {ins.label for ins in code if isinstance(ins, (T.Goto, T.IfFalse))}
    code = [ins for ins in code if not isinstance(ins, T.Label) or ins.name in targets]

    names = set()
    for ins in code:
        names |= set(cfg.uses(ins)) | {cfg.defined(ins), getattr(ins, "array", None)}
    return T.TacFunction(func.name, {n: v for n, v in func.vars.items() if n in names}, code)
