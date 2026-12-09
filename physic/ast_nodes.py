"""AST node definitions.

Every node carries its source span (line, col, end_col) for error messages, and the
checker fills in `ty` and the sigfig pass fills in `sf`. All are excluded from equality; dump()
shows `ty`/`sf` only once they are set (--emit=typed-ast), so golden AST files only show structure.
"""

from dataclasses import dataclass, field, fields
from fractions import Fraction
from typing import Optional


def _pos():
    return field(default=0, kw_only=True, repr=False, compare=False)


@dataclass
class Node:
    line: int = _pos()
    col: int = _pos()
    end_col: int = _pos()
    ty: object = field(default=None, kw_only=True, repr=False, compare=False)
    sf: object = field(default=None, kw_only=True, repr=False, compare=False)


# ---- unit expressions (inside [ ... ]) ----

@dataclass
class UnitSym(Node):
    symbol: str


@dataclass
class UnitOne(Node):
    pass


@dataclass
class UnitPow(Node):
    base: Node
    exp: int
    # (text, line, col, length) of the exponent as written, sign included, for UNIT007 (exp itself may be clamped)
    exp_src: tuple = field(repr=False, compare=False)


@dataclass
class UnitBin(Node):
    op: str          # '*' or '/'
    left: Node
    right: Node


# ---- types ----

@dataclass
class IntType(Node):
    pass


@dataclass
class AutoType(Node):
    pass


@dataclass
class QuantityTypeSpec(Node):
    unit: Node


# ---- expressions ----

@dataclass
class IntLit(Node):
    value: int


@dataclass
class DecLit(Node):
    text: str        # kept verbatim: significant figures depend on how the literal was written
    coef: int        # value = coef * 10**exp, coef holds every written digit (decimal_lit.py)
    exp: int
    sigfigs: int = field(repr=False)   # shown as sf= in typed-ast


@dataclass
class Name(Node):
    id: str


@dataclass
class Index(Node):
    base: Name
    index: Node


@dataclass
class BinOp(Node):
    op: str          # + - * / < > <= >= == !=
    left: Node
    right: Node


@dataclass
class Neg(Node):
    operand: Node


@dataclass
class Convert(Node):
    """Inserted by the checker: value * factor, converting between units of one dimension."""
    expr: Node
    factor: Fraction


# ---- statements ----

@dataclass
class VarDecl(Node):
    type: Node
    name: str
    init: Optional[Node] = None


@dataclass
class ArrayDecl(Node):
    type: Node
    name: str
    size: int


@dataclass
class Assign(Node):
    target: Node     # Name or Index
    value: Node


@dataclass
class If(Node):
    cond: Node
    then: Node
    else_: Optional[Node] = None


@dataclass
class While(Node):
    cond: Node
    body: Node


@dataclass
class Print(Node):
    value: Node


@dataclass
class Return(Node):
    value: Optional[Node] = None


@dataclass
class Block(Node):
    stmts: list


@dataclass
class Function(Node):
    name: str
    body: Block


@dataclass
class Program(Node):
    funcs: list


def dump(node, indent=0):
    """Indented tree text used by --emit=ast. Positions are omitted on purpose."""
    pad = "  " * indent
    if isinstance(node, list):
        return "\n".join(dump(n, indent) for n in node)
    if not isinstance(node, Node):
        return pad + repr(node)
    scalars, children = [], []
    for f in fields(node):
        if not f.repr:
            continue
        value = getattr(node, f.name)
        if f.name == "type" and node.ty is not None:
            continue  # the resolved type is already printed on the declaration line
        if isinstance(value, (Node, list)):
            children.append((f.name, value))
        elif isinstance(value, Fraction):
            scalars.append(f"{f.name}={value}")
        elif value is not None:
            scalars.append(f"{f.name}={value!r}")
    head = type(node).__name__ + (" " + " ".join(scalars) if scalars else "")
    if node.ty is not None:
        # declarations show the full QuantityType; expressions just the unit text
        head += " : " + (repr(node.ty) if isinstance(node, (VarDecl, ArrayDecl)) else str(node.ty))
    if node.sf is not None:
        head += f" sf={node.sf}"
    out = [pad + head]
    for name, value in children:
        if isinstance(value, list) and not value:
            continue
        out.append(f"{pad}  .{name}:")
        out.append(dump(value, indent + 2))
    return "\n".join(out)
