"""Type and dimension checking, auto inference, and insertion of unit-conversion nodes.

Types:
  INT           exact 64-bit integer, dimensionless
  NUMBER        a decimal literal (or arithmetic on literals) that has no unit yet; it takes
                the unit of whatever it is assigned to / added to / compared with
  QuantityType  a decimal with a unit (units.py)
"""

from .. import ast_nodes as A
from ..decimal_lit import INT64_MAX, MAX_EXP
from ..errors import CompileError, TypoSite
from ..units import DIMENSIONLESS, QuantityType, eval_unit
from .symbols import Symbol, SymbolTable


class _Named:
    def __init__(self, name):
        self.name = name

    def __str__(self):
        return self.name

    __repr__ = __str__


INT = _Named("int")
NUMBER = _Named("number")
MAX_ARRAY = 100000   # arrays live in the stack frame (8 MB by default) and codegen fills xs_sf element by element
# all arrays together: past ~8 MiB the frame overflows the default stack and the program segfaults on entry;
# 7 MiB leaves room for scalars, temps and libc. Bytes per element as codegen lays them out:
MAX_ARRAY_BYTES = 7 * 2**20
DEC_ELEMENT_BYTES = 16 + 8   # decimal value (coef, exp) + its xs_sf slot
INT_ELEMENT_BYTES = 8


def is_q(t):
    return isinstance(t, QuantityType)


def _is_int_literal(e):
    return isinstance(e, A.IntLit) or (isinstance(e, A.Neg) and _is_int_literal(e.operand))


def _literal_only(e):
    """True for a decimal literal expression or an int literal: these may take a unit from context."""
    return e.ty is NUMBER or _is_int_literal(e)


class _All:
    """After `return` nothing below runs, so there every variable counts as assigned."""

    def __contains__(self, _):
        return True


ALL = _All()


def _meet(a, b):
    """Variables assigned on both of two paths that join."""
    if a is ALL:
        return b
    if b is ALL:
        return a
    return a & b


def _err(code, msg, node):
    return CompileError(code, msg, node.line, node.col, max(node.end_col - node.col, 1))


class Checker:
    def __init__(self, trial=False):
        # trial: the typo fixer is testing a candidate; a literal's range error cannot be the candidate's fault
        # and would stop the check before the candidate's own type errors in the same statement, so skip it
        self.trial = trial
        self.symbols = SymbolTable()
        self.warnings = []
        self.current = None   # statement (or if/while condition) being checked, for the typo fixer
        self.assigned = set()   # scalar symbols certainly holding a value here (definite assignment), or ALL
        self.array_bytes = 0

    def check_program(self, prog):
        if len(prog.funcs) != 1 or prog.funcs[0].name != "main":
            f = next((f for f in prog.funcs if f.name != "main"), prog.funcs[-1])
            raise _err("SEM001", "a program must contain exactly one function, 'int main()'", f)
        try:
            self.block(prog.funcs[0].body)
        except CompileError as e:
            e.stmt = self.current
            raise
        return prog

    # ---------- statements ----------

    def block(self, b):
        self.symbols.push()
        for s in b.stmts:
            self.stmt(s)
        self.symbols.pop()

    def stmt(self, s):
        if not isinstance(s, (A.Block, A.If, A.While)):
            self.current = s
        getattr(self, "stmt_" + type(s).__name__)(s)

    def stmt_Block(self, s):
        self.block(s)

    def _decl_type(self, t):
        if isinstance(t, A.IntType):
            return INT
        if isinstance(t, A.QuantityTypeSpec):
            return eval_unit(t.unit)
        return None   # auto

    def stmt_VarDecl(self, s):
        declared = self._decl_type(s.type)
        if s.init is not None:
            init = self.expr(s.init)
            if declared is None:
                # auto: take the initializer's type; a bare literal becomes a dimensionless quantity
                declared = DIMENSIONLESS if init.ty is NUMBER else init.ty
            s.init = self.coerce(init, declared, s)
        elif declared is None:
            raise _err("SEM004", f"'auto {s.name}' needs an initializer to infer its type", s)
        s.ty = declared
        sym = Symbol(s.name, declared, None, s)
        self.symbols.declare(sym)
        if s.init is not None:
            self._assign(sym)

    def stmt_ArrayDecl(self, s):
        declared = self._decl_type(s.type)
        if declared is None:
            raise _err("SEM005", "an array cannot be declared auto", s)
        if not 1 <= s.size <= MAX_ARRAY:
            raise _err("SEM006", f"array size must be between 1 and {MAX_ARRAY}", s)
        self.array_bytes += s.size * (INT_ELEMENT_BYTES if declared is INT else DEC_ELEMENT_BYTES)
        if self.array_bytes > MAX_ARRAY_BYTES:
            raise _err("SEM017", f"arrays need {self.array_bytes} bytes of stack in total, "
                                 f"at most {MAX_ARRAY_BYTES}", s)
        s.ty = declared
        self.symbols.declare(Symbol(s.name, declared, s.size, s))

    def stmt_Assign(self, s):
        # a scalar target is written, not read, so it may still be unassigned here
        sym = self._scalar(s.target) if isinstance(s.target, A.Name) else None
        if sym is None:
            self.expr(s.target)
        s.value = self.coerce(self.expr(s.value), s.target.ty, s)
        if sym is not None:
            self._assign(sym)

    def stmt_If(self, s):
        s.cond = self.condition(s.cond)
        before = self._snapshot()
        self.stmt(s.then)
        after_then, self.assigned = self.assigned, before
        if s.else_ is not None:
            self.stmt(s.else_)
        self.assigned = _meet(after_then, self.assigned)   # without else: just `before`

    def stmt_While(self, s):
        s.cond = self.condition(s.cond)
        before = self._snapshot()
        self.stmt(s.body)
        self.assigned = before   # the body may run zero times

    def _snapshot(self):
        return self.assigned if self.assigned is ALL else set(self.assigned)

    def _assign(self, sym):
        if self.assigned is not ALL:
            self.assigned.add(sym)

    def stmt_Print(self, s):
        s.value = self.expr(s.value)

    def stmt_Return(self, s):
        if s.value is not None:
            s.value = self.coerce(self.expr(s.value), INT, s)
        self.assigned = ALL

    def condition(self, e):
        self.current = e
        e = self.expr(e)
        if e.ty is not INT:
            raise _err("SEM007", f"condition must be an int or a comparison, not {e.ty}", e)
        return e

    # ---------- conversions ----------

    def coerce(self, e, target, at, code="UNIT004", message=None):
        """Make expression e usable where type `target` is expected (assignment, +, -, compare).
        Same dimension but different scale -> wrap in Convert with the exact factor."""
        message = message or f"cannot assign {e.ty} to {target}"
        if target is INT:
            if e.ty is INT:
                return e
            raise _err("SEM011", message, at)
        # target is a quantity
        if is_q(e.ty):
            if not e.ty.same_dimension(target):
                raise _err(code, message, at)
            if e.ty.scale != target.scale:
                # e.g. km -> m: value * (1000 / 1); TAC turns the fraction into a mul and/or div
                return A.Convert(e, e.ty.scale / target.scale, ty=target, line=e.line, col=e.col, end_col=e.end_col)
            return e
        if e.ty is NUMBER or _is_int_literal(e):
            # A unit-less literal is read in the target's unit: [m] d = 100.0 means 100.0 m.
            # The type goes down through unary minus too, so the sigfig pass sees -100 as a quantity.
            n = e
            while isinstance(n, A.Neg):
                n.ty, n = target, n.operand
            n.ty = target
            return e
        # an int variable is exact and dimensionless: only a dimensionless quantity accepts it
        if e.ty is INT and target.same_dimension(DIMENSIONLESS):
            return A.Convert(e, 1 / target.scale, ty=target, line=e.line, col=e.col, end_col=e.end_col)
        # only an int variable is left here (types are int, number, or a quantity)
        raise _err(code, message, at)

    # ---------- expressions ----------

    def expr(self, e):
        getattr(self, "expr_" + type(e).__name__)(e)
        return e

    def expr_IntLit(self, e):
        if e.value > INT64_MAX and not self.trial:
            raise _err("SEM013", "integer literal does not fit in 64 bits", e)
        e.ty = INT

    def expr_DecLit(self, e):
        if e.coef > INT64_MAX and not self.trial:
            raise _err("SEM014", "decimal literal has too many digits (coefficient must fit in 64 bits)", e)
        if abs(e.exp) > MAX_EXP and not self.trial:
            raise _err("SEM015", f"decimal literal exponent is out of range (at most {MAX_EXP} in magnitude)", e)
        e.ty = NUMBER

    def _lookup(self, name_node):
        sym = self.symbols.lookup(name_node.id)
        if sym is None:
            e = _err("SEM003", f"'{name_node.id}' is not declared", name_node)
            e.typo = TypoSite("name", name_node.line, name_node.col, name_node.id, self.symbols.visible())
            raise e
        return sym

    def _scalar(self, e):
        sym = self._lookup(e)
        if sym.array_size is not None:
            raise _err("SEM008", f"'{e.id}' is an array; use '{e.id}[index]'", e)
        e.ty = sym.type
        return sym

    def expr_Name(self, e):
        sym = self._scalar(e)
        if sym not in self.assigned:
            # a warning, not an error: the spec's own "[J] e; [N*m] tq; e = tq;" must compile (it reads 0)
            self.warnings.append(_err("SEM016", f"'{e.id}' may be used before it is assigned a value", e))
            self._assign(sym)   # report each variable once per path, not at every later read

    def expr_Index(self, e):
        sym = self._lookup(e.base)
        if sym.array_size is None:
            raise _err("SEM009", f"'{e.base.id}' is not an array", e.base)
        e.index = self.expr(e.index)
        if e.index.ty is not INT:
            raise _err("SEM010", f"array index must be int, not {e.index.ty}", e.index)
        e.ty = sym.type

    def expr_Neg(self, e):
        e.operand = self.expr(e.operand)
        e.ty = e.operand.ty

    def expr_BinOp(self, e):
        e.left, e.right = self.expr(e.left), self.expr(e.right)
        lt, rt = e.left.ty, e.right.ty
        if e.op in ("*", "/"):
            e.ty = self._mul_type(e.op, e.left, e.right)
            return
        # + - and comparisons: both sides must have the same dimension
        verb = {"+": "add", "-": "subtract"}.get(e.op, "compare")
        message = f"cannot {verb} {lt} and {rt}"
        code = {"add": "UNIT001", "subtract": "UNIT002", "compare": "UNIT003"}[verb]
        if is_q(lt) or is_q(rt):
            # the right side is converted into the left side's unit (unless only the right has one)
            if is_q(lt):
                e.right = self.coerce(e.right, lt, e, code, message)
                result = lt
            else:
                e.left = self.coerce(e.left, rt, e, code, message)
                result = rt
        elif lt is INT and rt is INT:
            result = INT
        else:
            result = self._unitless_mix(e.left, e.right)
        e.ty = result if verb != "compare" else INT

    @staticmethod
    def _unitless_mix(left, right):
        # Only pure-literal arithmetic stays `number`; an int variable pins it to dimensionless,
        # otherwise `[m] d = i * 1.0;` would silently give the int a unit.
        return NUMBER if _literal_only(left) and _literal_only(right) else DIMENSIONLESS

    @classmethod
    def _mul_type(cls, op, left, right):
        lt, rt = left.ty, right.ty
        if lt is INT and rt is INT:
            return INT
        if not (is_q(lt) or is_q(rt)):
            return cls._unitless_mix(left, right)
        # int and unit-less literals are dimensionless factors
        lq = lt if is_q(lt) else DIMENSIONLESS
        rq = rt if is_q(rt) else DIMENSIONLESS
        return lq * rq if op == "*" else lq / rq


def check(program, trial=False):
    """Annotate the AST in place. Returns (program, warnings)."""
    c = Checker(trial)
    return c.check_program(program), c.warnings
