"""AST node definitions.

Every node carries its source span (line, col, end_col) for error messages.
Spans are excluded from equality and from dump(), so golden AST files only show structure.
"""

from dataclasses import dataclass, field, fields
from typing import Optional


def _pos():
    return field(default=0, kw_only=True, repr=False, compare=False)


@dataclass
class Node:
    line: int = _pos()
    col: int = _pos()
    end_col: int = _pos()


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
        if isinstance(value, (Node, list)):
            children.append((f.name, value))
        elif value is not None:
            scalars.append(f"{f.name}={value!r}")
    out = [pad + type(node).__name__ + (" " + " ".join(scalars) if scalars else "")]
    for name, value in children:
        if isinstance(value, list) and not value:
            continue
        out.append(f"{pad}  .{name}:")
        out.append(dump(value, indent + 2))
    return "\n".join(out)
