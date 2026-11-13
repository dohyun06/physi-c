"""Basic blocks, the flow graph, and def/use helpers shared by the optimizer passes."""

from dataclasses import dataclass, field, replace

from ..ir import tac as T

# operand fields of each instruction (array names in Load/Store are not operands)
USES = {T.Copy: ("src",), T.Bin: ("a", "b"), T.Neg: ("a",), T.IntToDec: ("src",), T.Min: ("a", "b"),
        T.Call: ("args",), T.Load: ("index",), T.Store: ("index", "src"), T.IfFalse: ("a", "b"),
        T.Print: ("value", "sf"), T.Return: ("value",)}
JUMPS = (T.Goto, T.IfFalse, T.Return)


def is_var(op):
    return isinstance(op, str)


def defined(ins):
    """The variable an instruction assigns, or None."""
    return getattr(ins, "dst", None)


def operands(ins):
    out = []
    for f in USES.get(type(ins), ()):
        v = getattr(ins, f)
        out += v if isinstance(v, list) else [v]
    return [op for op in out if op is not None]


def uses(ins):
    return [op for op in operands(ins) if is_var(op)]


def map_uses(ins, fn):
    """A copy of ins with every operand op replaced by fn(op)."""
    changes = {}
    for f in USES.get(type(ins), ()):
        v = getattr(ins, f)
        if isinstance(v, list):
            changes[f] = [fn(op) for op in v]
        elif v is not None:
            changes[f] = fn(v)
    return replace(ins, **changes)


@dataclass
class Block:
    start: int                  # code[start:end] is the block
    end: int
    succ: list = field(default_factory=list)
    pred: list = field(default_factory=list)


def blocks(code):
    """Partition code into basic blocks and link the flow graph (indices into the result).

    Leaders (course notes): the first instruction, every jump target (a Label), and every
    instruction right after a jump, conditional jump, or return.
    """
    leaders = {0}
    for i, ins in enumerate(code):
        if isinstance(ins, T.Label):
            leaders.add(i)
        elif isinstance(ins, JUMPS):
            leaders.add(i + 1)
    starts = sorted(i for i in leaders if i < len(code))
    bs = [Block(s, e) for s, e in zip(starts, starts[1:] + [len(code)])]
    at_label = {code[b.start].name: n for n, b in enumerate(bs) if isinstance(code[b.start], T.Label)}
    for n, b in enumerate(bs):
        last = code[b.end - 1]
        if isinstance(last, (T.Goto, T.IfFalse)):
            b.succ.append(at_label[last.label])
        if not isinstance(last, (T.Goto, T.Return)) and n + 1 < len(bs):
            b.succ.append(n + 1)
        for s in b.succ:
            bs[s].pred.append(n)
    return bs


def reachable(bs):
    """Indices of blocks reachable from the entry block."""
    seen, stack = set(), [0] if bs else []
    while stack:
        n = stack.pop()
        if n not in seen:
            seen.add(n)
            stack += bs[n].succ
    return seen
