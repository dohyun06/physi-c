"""Copy propagation, local to each basic block.

Forward: after `x = y`, uses of x become y until x or y is redefined in the block.
Backward (copy coalescing): `t = <expr>` immediately followed by `x = t`, with t dead after the
copy, becomes `x = <expr>` (e.g. `t6 = i + 1; i = t6` -> `i = i + 1`); DCE then drops t.
Array names are not operands, so they are never replaced.
"""

from dataclasses import replace

from ..ir import tac as T
from . import cfg, dce


def forward(code, bs):
    out = []
    for b in bs:
        copies = {}                         # x -> y for live copies `x = y` in this block
        for ins in code[b.start:b.end]:
            ins = cfg.map_uses(ins, lambda op: copies.get(op, op) if cfg.is_var(op) else op)
            d = cfg.defined(ins)
            if d is not None:
                copies = {x: y for x, y in copies.items() if d not in (x, y)}
                if isinstance(ins, T.Copy) and cfg.is_var(ins.src) and ins.src != d:
                    copies[d] = ins.src
            out.append(ins)
    return out


def coalesce(code, bs):
    live = dce.live_after(code, bs)
    out, skip = [], False
    for i, ins in enumerate(code):
        if skip:
            skip = False
            continue
        nxt = code[i + 1] if i + 1 < len(code) else None
        d = cfg.defined(ins)
        if (d is not None and isinstance(nxt, T.Copy) and nxt.src == d and nxt.dst != d
                and d not in live[i + 1]):
            out.append(replace(ins, dst=nxt.dst))
            skip = True
        else:
            out.append(ins)
    return out


def run(func):
    code = forward(func.code, cfg.blocks(func.code))
    code = coalesce(code, cfg.blocks(code))
    return T.TacFunction(func.name, func.vars, code)
