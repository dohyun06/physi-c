"""Three-address code: AST (typed, with Convert nodes and symbolic sf) -> one flat TacFunction.

Units are gone here: the checker already made every conversion explicit, so each value is
either `int` (int64) or `dec` (decimal). With sigfigs on, each decimal variable x has an int
companion x_sf holding its significant-figure count; EXACT is the constant 99.
"""

import re
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Optional

from .. import ast_nodes as A
from ..errors import CompileError
from ..semantic.checker import INT, NUMBER
from ..semantic.sigfigs import EXACT, AddRule, Const, Var
from ..semantic.sigfigs import Min as SfMin

SF_EXACT = 99   # above the max precision 18, so it never wins a min (DESIGN §9)
WIDE_PRECISION = 18   # the runtime's widest precision (--precision is at most 18), for Bin.wide
COMPARE = ("<", ">", "<=", ">=", "==", "!=")


# ---------- operands ----------

@dataclass(frozen=True)
class IntConst:
    value: int

    def __str__(self):
        return str(self.value)


@dataclass(frozen=True)
class DecConst:
    coef: int
    exp: int

    @property
    def value(self):
        return Decimal(f"{self.coef}E{self.exp}")

    def __str__(self):
        return format(self.value, "f")   # plain notation: (1000, -1) -> 100.0


# ---------- instructions ----------

@dataclass
class Copy:
    dst: str
    src: object

    def __str__(self):
        return f"{self.dst} = {self.src}"


@dataclass
class Bin:
    dst: str
    op: str
    a: object
    b: object
    kind: str
    # wide: computed at WIDE_PRECISION instead of --precision. A unit conversion multiplies by its numerator this
    # way so the whole factor is rounded once, by the division that follows (or not at all in a comparison).
    wide: bool = False

    def __str__(self):
        return f"{self.dst} = {self.a} {self.op} {self.b}" + (" (wide)" if self.wide else "")


@dataclass
class Neg:
    dst: str
    a: object
    kind: str

    def __str__(self):
        return f"{self.dst} = - {self.a}"


@dataclass
class IntToDec:
    dst: str
    src: object

    def __str__(self):
        return f"{self.dst} = itod {self.src}"


@dataclass
class Min:
    dst: str
    a: object
    b: object

    def __str__(self):
        return f"{self.dst} = min {self.a}, {self.b}"


@dataclass
class Call:
    dst: str
    func: str
    args: list

    def __str__(self):
        return f"{self.dst} = call {self.func}(" + ", ".join(map(str, self.args)) + ")"


@dataclass
class Load:
    dst: str
    array: str
    index: object

    def __str__(self):
        return f"{self.dst} = {self.array}[{self.index}]"


@dataclass
class Store:
    array: str
    index: object
    src: object

    def __str__(self):
        return f"{self.array}[{self.index}] = {self.src}"


@dataclass
class Label:
    name: str

    def __str__(self):
        return f"{self.name}:"


@dataclass
class Goto:
    label: str

    def __str__(self):
        return f"goto {self.label}"


@dataclass
class IfFalse:
    a: object
    op: str
    b: object
    label: str
    kind: str

    def __str__(self):
        return f"ifFalse {self.a} {self.op} {self.b} goto {self.label}"


@dataclass
class Print:
    value: object
    kind: str
    unit: str
    sf: object = None

    def __str__(self):
        s = f"print {self.value}"
        if self.sf is not None:
            s += f" sf={self.sf}"
        return s + (f' "{self.unit}"' if self.unit else "")


@dataclass
class Return:
    value: object

    def __str__(self):
        return f"return {self.value}"


# ---------- function ----------

@dataclass
class VarInfo:
    kind: str                   # 'int' or 'dec'
    size: Optional[int] = None  # array length, None for scalars
    temp: bool = False
    init: int = 0               # starting value (sf slots of variables start exact = 99), int vars only


@dataclass
class TacFunction:
    name: str
    vars: dict = field(default_factory=dict)
    code: list = field(default_factory=list)

    def __str__(self):
        out = [f"func {self.name}"]
        for kind in ("dec", "int"):
            names = [_decl_text(n, v) for n, v in self.vars.items() if v.kind == kind and not v.temp]
            if names:
                out.append(f"  {kind} " + ", ".join(names))
        for ins in self.code:
            out.append(str(ins) if isinstance(ins, Label) else "  " + str(ins))
        return "\n".join(out)


def _decl_text(name, v):
    if v.size is None:
        return name
    return f"{name}[{v.size}]" + (f"={v.init}" if v.init else "")


def is_dec(e):
    return e.ty is not INT and e.ty is not None


def _unit_text(ty):
    text = "" if ty is INT or ty is NUMBER else str(ty)
    return "" if text == "1" else text


class Lowering:
    def __init__(self, sigfigs):
        self.sigfigs = sigfigs
        self.f = TacFunction("main")
        self.scopes = [{}]
        self.ntemp = self.nlabel = 0

    # ---------- names ----------

    def emit(self, ins):
        self.f.code.append(ins)

    def temp(self, kind):
        self.ntemp += 1
        name = f"t{self.ntemp}"
        self.f.vars[name] = VarInfo(kind, temp=True)
        return name

    def label(self):
        self.nlabel += 1
        return f"L{self.nlabel}"

    def sf_name(self, name):
        """The sf companion of a variable or temp (created on first use)."""
        sf = name + "_sf"
        if sf not in self.f.vars:
            info = self.f.vars[name]
            # a variable whose declaration was skipped (if (0) [m] x = 1.;) still holds the exact 0,
            # so its sf slot must start exact too, not 0; temps are always written before they are read
            self.f.vars[sf] = VarInfo("int", info.size, info.temp, 0 if info.temp else SF_EXACT)
        return sf

    def declare(self, name, kind, size=None):
        # Rename a name already used in this function to name.2, name.3 ... ('.' is not legal in source).
        # Also dodge temp names (t1) and another variable's sf companion (d_sf).
        cand, n = name, 1
        while cand in self.f.vars or cand + "_sf" in self.f.vars or re.fullmatch(r"t\d+(_sf)?", cand):
            n += 1
            cand = f"{name}.{n}"
        self.f.vars[cand] = VarInfo(kind, size)
        if self.sigfigs and kind == "dec":
            self.sf_name(cand)
        self.scopes[-1][name] = cand
        return cand

    def resolve(self, name):
        for scope in reversed(self.scopes):
            if name in scope:
                return scope[name]
        raise KeyError(name)

    # ---------- statements ----------

    def function(self, fn):
        self.block(fn.body, new_scope=False)
        if not self.f.code or not isinstance(self.f.code[-1], Return):
            self.emit(Return(IntConst(0)))
        return self.f

    def block(self, b, new_scope=True):
        if new_scope:
            self.scopes.append({})
        for s in b.stmts:
            self.stmt(s)
        if new_scope:
            self.scopes.pop()

    def stmt(self, s):
        # sf facts recorded while lowering one statement's expressions (see sf())
        self.sf_info, self.sf_cache = {}, {}
        getattr(self, "stmt_" + type(s).__name__)(s)

    def stmt_Block(self, s):
        self.block(s)

    def stmt_VarDecl(self, s):
        kind = "dec" if is_dec(s) else "int"
        if s.init is not None:
            value = self.expr(s.init)
            sf = self.value_sf(s.init, value)
        else:
            value, sf = (DecConst(0, 0) if kind == "dec" else IntConst(0)), IntConst(SF_EXACT)
        # declared after the initializer, like the checker: `int a = a + 1;` reads the outer a
        self.assign(self.declare(s.name, kind), value, sf)

    def stmt_ArrayDecl(self, s):
        self.declare(s.name, "dec" if is_dec(s) else "int", s.size)  # zero-filled by codegen

    def stmt_Assign(self, s):
        t = s.target
        if isinstance(t, A.Index):
            index = self.expr(t.index)
            value = self.expr(s.value)
            sf = self.value_sf(s.value, value)
            arr = self.resolve(t.base.id)
            self.emit(Store(arr, index, value))
            if sf is not None:
                self.emit(Store(self.sf_name(arr), index, sf))
        else:
            value = self.expr(s.value)
            self.assign(self.resolve(t.id), value, self.value_sf(s.value, value))

    def assign(self, var, value, sf):
        self.emit(Copy(var, value))
        if self.sigfigs and self.f.vars[var].kind == "dec" and sf != var + "_sf":
            self.emit(Copy(var + "_sf", sf))

    def stmt_If(self, s):
        # if:      ifFalse c goto Lend; then; Lend:
        # if/else: ifFalse c goto Lelse; then; goto Lend; Lelse: else; Lend:
        l_else = self.label()
        self.branch_false(s.cond, l_else)
        self.stmt(s.then)
        if s.else_ is None:
            self.emit(Label(l_else))
            return
        l_end = self.label()
        self.emit(Goto(l_end))
        self.emit(Label(l_else))
        self.stmt(s.else_)
        self.emit(Label(l_end))

    def stmt_While(self, s):
        # textbook pattern: L_start: ifFalse cond goto L_end; body; goto L_start; L_end:
        l_start, l_end = self.label(), self.label()
        self.emit(Label(l_start))
        self.branch_false(s.cond, l_end)
        self.stmt(s.body)
        self.emit(Goto(l_start))
        self.emit(Label(l_end))

    def stmt_Print(self, s):
        value = self.expr(s.value)
        kind = "dec" if is_dec(s.value) else "int"
        self.emit(Print(value, kind, _unit_text(s.value.ty), self.value_sf(s.value, value)))

    def stmt_Return(self, s):
        self.emit(Return(self.expr(s.value) if s.value is not None else IntConst(0)))

    def branch_false(self, cond, label):
        if isinstance(cond, A.BinOp) and cond.op in COMPARE:
            a, b, kind = self.compare_operands(cond)
            self.emit(IfFalse(a, cond.op, b, label, kind))
        else:
            self.emit(IfFalse(self.expr(cond), "!=", IntConst(0), label, "int"))

    def compare_operands(self, e):
        if isinstance(e.left, A.Convert) or isinstance(e.right, A.Convert):
            # compare without rounding a conversion: a < b*p/q  <=>  a*q < b*p (p, q > 0), both products wide
            fl = e.left.factor if isinstance(e.left, A.Convert) else 1
            fr = e.right.factor if isinstance(e.right, A.Convert) else 1
            sides = []
            for node, n in ((e.left, fl.numerator * fr.denominator), (e.right, fr.numerator * fl.denominator)):
                inner = node.expr if isinstance(node, A.Convert) else node
                sides.append(self.wide_mul(self.as_dec(self.expr(inner), inner), n, e))
            return sides[0], sides[1], "dec"
        a, b = self.expr(e.left), self.expr(e.right)
        if is_dec(e.left) or is_dec(e.right):
            return self.as_dec(a, e.left), self.as_dec(b, e.right), "dec"
        return a, b, "int"

    # ---------- expressions ----------

    def as_dec(self, op, node):
        """Operand of node, converted to dec if node is an int expression."""
        if is_dec(node):
            return op
        if isinstance(op, IntConst):
            return DecConst(op.value, 0)
        t = self.temp("dec")
        self.emit(IntToDec(t, op))
        return t

    def expr(self, e):
        return getattr(self, "expr_" + type(e).__name__)(e)

    def expr_IntLit(self, e):
        return DecConst(e.value, 0) if is_dec(e) else IntConst(e.value)

    def expr_DecLit(self, e):
        return DecConst(e.coef, e.exp)

    def expr_Name(self, e):
        return self.resolve(e.id)

    def expr_Index(self, e):
        index = self.expr(e.index)
        arr = self.resolve(e.base.id)
        t = self.temp("dec" if is_dec(e) else "int")
        self.emit(Load(t, arr, index))
        if is_dec(e):
            self.sf_info[id(e.sf)] = (arr, index, t)
        return t

    def expr_Neg(self, e):
        a = self.expr(e.operand)
        t = self.temp("dec" if is_dec(e) else "int")
        self.emit(Neg(t, a, "dec" if is_dec(e) else "int"))
        return t

    def expr_Convert(self, e):
        # value * p/q: a wide multiply by the numerator, then one rounding by the division by the denominator
        x = self.wide_mul(self.as_dec(self.expr(e.expr), e.expr), e.factor.numerator, e)
        q = self.factor_const(e.factor.denominator, e)
        if q.coef == 1:
            return x
        t = self.temp("dec")
        self.emit(Bin(t, "/", x, q, "dec"))
        return t

    def factor_const(self, n, e):
        if n > 2**63 - 1:
            # the runtime keeps decimal coefficients in int64 (e.g. Gm^3 -> m^3 needs 10^27)
            raise CompileError("UNIT008", f"unit conversion factor {e.factor if isinstance(e, A.Convert) else n} "
                               "is too large for 64-bit decimals", e.line, e.col, max(e.end_col - e.col, 1))
        return DecConst(n, 0)

    def wide_mul(self, x, n, e):
        c = self.factor_const(n, e)
        if n == 1:
            return x
        t = self.temp("dec")
        self.emit(Bin(t, "*", x, c, "dec", wide=True))
        return t

    def expr_BinOp(self, e):
        if e.op in COMPARE:
            # a comparison used as a value: t = 0; ifFalse a op b goto L; t = 1; L:
            a, b, kind = self.compare_operands(e)
            t, end = self.temp("int"), self.label()
            self.emit(Copy(t, IntConst(0)))
            self.emit(IfFalse(a, e.op, b, end, kind))
            self.emit(Copy(t, IntConst(1)))
            self.emit(Label(end))
            return t
        a, b = self.expr(e.left), self.expr(e.right)
        kind = "dec" if is_dec(e) else "int"
        if kind == "dec":
            a, b = self.as_dec(a, e.left), self.as_dec(b, e.right)
        t = self.temp(kind)
        self.emit(Bin(t, e.op, a, b, kind))
        if kind == "dec" and e.op in "+-":
            self.sf_info[id(e.sf)] = (a, b, t)
        return t

    # ---------- significant figures ----------

    def value_sf(self, node, op):
        """sf operand for the value `op` of expression node (None if off or not decimal).
        Emitted lazily at the statement's sink, before the value is copied anywhere."""
        if not self.sigfigs or not is_dec(node):
            return None
        return self.sf(node.sf if node.sf is not None else EXACT, op)

    def sf(self, s, op):
        """Translate symbolic sf `s` into an operand; op is the value it belongs to (names Min results).
        AddRule and array-element Vars are matched by identity to the nodes lowered in this statement."""
        if s is EXACT:
            return IntConst(SF_EXACT)
        if isinstance(s, Const):
            return IntConst(s.n)
        if id(s) in self.sf_cache:
            return self.sf_cache[id(s)]
        if isinstance(s, Var) and id(s) in self.sf_info:
            arr, index, t = self.sf_info[id(s)]
            out = self.sf_name(t)
            self.emit(Load(out, self.sf_name(arr), index))
        elif isinstance(s, Var):
            return self.sf_name(self.resolve(s.name))
        elif isinstance(s, SfMin):
            out = self.sf_name(op)
            args = [self.sf(a, None) for a in s.args]
            self.emit(Min(out, args[0], args[1]))
            for a in args[2:]:
                self.emit(Min(out, out, a))
        elif isinstance(s, AddRule):
            a, b, t = self.sf_info[id(s)]
            a_sf, b_sf = self.sf(s.left, a), self.sf(s.right, b)
            out = self.sf_name(t)
            self.emit(Call(out, "sf_add", [a, a_sf, b, b_sf, t]))
        else:
            raise TypeError(s)
        self.sf_cache[id(s)] = out
        return out


def build(program, sigfigs=True):
    """Lower the (single-function) program to a TacFunction."""
    return Lowering(sigfigs).function(program.funcs[0])
