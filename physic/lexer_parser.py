"""Lexing and parsing with Lark (LALR), plus the parse tree -> AST transform."""

import re
from pathlib import Path

from lark import Lark, Transformer, v_args
from lark.exceptions import UnexpectedCharacters, UnexpectedToken, VisitError
from lark.lexer import PatternStr

from . import ast_nodes as A
from .decimal_lit import parse_decimal
from .errors import CompileError
from .units import split_symbol

INT64_MAX = 2**63 - 1

_parser = Lark(
    (Path(__file__).parent / "grammar" / "physic.lark").read_text(encoding="utf-8"),
    parser="lalr",
    lexer="basic",
    propagate_positions=True,
    maybe_placeholders=True,
)

# When several tokens could come next, name the closing bracket first: an unclosed
# bracket is by far the most common cause ("[m/s^2 g" -> expected ']').
_PREFERRED = ["RSQB", "RPAR", "RBRACE", "SEMICOLON"]
_FRIENDLY = {"NAME": "identifier", "INT_LIT": "integer", "DEC_LIT": "decimal", "COMPARE_OP": "comparison"}


def _describe_terminal(name):
    if name in _FRIENDLY:
        return _FRIENDLY[name]
    try:
        pattern = _parser.get_terminal(name).pattern
    except KeyError:
        return name
    return f"'{pattern.value}'" if isinstance(pattern, PatternStr) else name


def _lex_error(e):
    return CompileError("LEX001", f"unexpected character {e.char!r}", e.line, e.column)


def _short(tok):
    """Token text for a message: a megabyte-long name must not become a megabyte-long error line."""
    return str(tok) if len(tok) <= 40 else str(tok)[:37] + "..."


def _syntax_error(e, source):
    tok = e.token
    if tok.type == "$END":
        return CompileError("SYN001", "unexpected end of input", max(e.line, 0), max(e.column, 0))
    # e.expected comes from an LALR state whose lookaheads were merged with other contexts,
    # so it can list tokens that are not actually valid here; accepts() replays the parser
    # on each candidate token and keeps only the truly acceptable ones.
    expected = e.interactive_parser.accepts() - {"$END"} or e.expected
    preferred = [t for t in _PREFERRED if t in expected]
    if preferred:
        want = _describe_terminal(preferred[0])
    else:
        want = "one of " + ", ".join(sorted(_describe_terminal(t) for t in expected))
    err = CompileError("SYN002", f"expected {want} but found {_short(tok)!r}", tok.line, tok.column, len(tok))
    err.hint = _unit_hint(tok, source)
    return err


_OPERAND_END = ("NAME", "INT_LIT", "DEC_LIT", "RPAR", "RSQB")   # a '-' right after one of these is binary


def _unit_hint(tok, source):
    """`100m` / `100 m^2`: a unit written after a number. Returns a hint line, or None for any other error."""
    if tok.type != "NAME" or not split_symbol(str(tok)):
        return None
    # the grammar does not hand over the previous token, so lex again (error path only);
    # a bad character later in the file must not cost the hint, so keep the tokens lexed before it
    toks = []
    try:
        for t in _parser.lex(source):
            toks.append(t)
    except UnexpectedCharacters:
        pass
    k = next((i for i, t in enumerate(toks) if t.start_pos == tok.start_pos), None)
    if not k or toks[k - 1].type not in ("INT_LIT", "DEC_LIT"):
        return None
    # inside an unclosed '[': a unit type (`[m/s^2 g`) or an array index (`xs[1 m]`), where a unit never belongs
    for b in range(k - 2, -1, -1):
        if toks[b].type in ("LSQB", "RSQB", "SEMICOLON", "EQUAL", "LBRACE", "RBRACE"):
            if toks[b].type == "LSQB":
                return None
            break
    text = str(tok)
    j = k + 1

    def power(j, text):
        if j + 1 < len(toks) and toks[j].type == "CIRCUMFLEX":
            neg = toks[j + 1].type == "MINUS"
            if j + 1 + neg < len(toks) and toks[j + 1 + neg].type == "INT_LIT":
                return j + 2 + neg, text + "^" + "-" * neg + str(toks[j + 1 + neg])
        return j, text

    j, text = power(j, text)
    while j + 1 < len(toks) and str(toks[j]) in "*/" and toks[j + 1].type == "NAME" and split_symbol(str(toks[j + 1])):
        j, text = power(j + 2, text + str(toks[j]) + str(toks[j + 1]))
    n, i = str(toks[k - 1]), k - 1
    # a unary minus belongs to the number (`[m] d = -2 m;`); after an operand it is a binary minus (`a - 2 m`)
    if i >= 1 and toks[i - 1].type == "MINUS" and (i < 2 or toks[i - 2].type not in _OPERAND_END):
        n, i = "-" + n, i - 1
    before = lambda d: toks[i - d] if i - d >= 0 else None   # noqa: E731
    # a bare number means the OTHER side's unit, so `d = 2 km` with [m] d would silently mean 2 m: offer both ways
    other = f"drop the unit (then {n} is in the unit of the other operand), or declare it: [{text}] c = {n};"
    if before(1) is None or before(1).type != "EQUAL":
        return other
    name, kind = before(2), before(3)
    if name is not None and name.type == "NAME" and kind is not None and kind.type in ("RSQB", "INT", "AUTO"):
        if kind.type == "RSQB":
            # `[km] d = 2 m;`: the written type is kept, the number is converted into it
            b, depth = i - 3, 0
            while b >= 0:
                depth += (toks[b].type == "RSQB") - (toks[b].type == "LSQB")
                if depth == 0:
                    break
                b -= 1
            declared = source[toks[b].start_pos:kind.end_pos] if b >= 0 else f"[{text}]"
            if "".join(declared.split()) != f"[{text}]":
                return (f"drop the unit (then {n} is in the unit of '{name}'), "
                        f"or convert: [{text}] c = {n}; {declared} {name} = c;")
        return f"units belong to the type: [{text}] {name} = {n};"
    target = _target_start(toks, i - 1)
    if target is None:
        return other
    lhs = source[target:before(1).start_pos].strip()
    return f"drop the unit (then {n} is in the unit of '{lhs}'), or convert: [{text}] c = {n}; {lhs} = c;"


def _target_start(toks, eq):
    """Source offset where the assignment target (`x` or `xs[...]`) starts, or None."""
    i = eq - 1
    if i >= 0 and toks[i].type == "RSQB":
        depth = 0
        while i >= 0:
            depth += (toks[i].type == "RSQB") - (toks[i].type == "LSQB")
            if depth == 0:
                break
            i -= 1
        i -= 1
    return toks[i].start_pos if i >= 0 and toks[i].type == "NAME" else None


_COMMENTS = re.compile(r"//[^\n]*|/\*.*?\*/|/\*", re.DOTALL)


def _check_comments(source):
    """Without this, an unclosed /* lexes as '/' '*' and surfaces as a confusing SyntaxError.
    Scanning comments in order keeps a /* inside a // comment from counting.
    Also rejects a file with no code at all (empty, blank, or only comments)."""
    for m in _COMMENTS.finditer(source):
        if m.group() == "/*":
            line = source.count("\n", 0, m.start()) + 1
            col = m.start() - (source.rfind("\n", 0, m.start()) + 1) + 1
            raise CompileError("LEX002", "unterminated /* comment", line, col, 2)
    if not _COMMENTS.sub(" ", source).strip(" \t\f\r\n"):   # the grammar's WS only, not Unicode spaces
        raise CompileError("SYN004", "empty program: the file contains no code")


def tokens(source):
    """Token list for --emit=tokens (comments and whitespace already dropped)."""
    _check_comments(source)
    try:
        return list(_parser.lex(source))
    except UnexpectedCharacters as e:
        raise _lex_error(e) from None


def parse(source):
    """Source text -> A.Program. Raises CompileError (LexError / SyntaxError)."""
    _check_comments(source)
    try:
        tree = _parser.parse(source)
    except UnexpectedCharacters as e:
        raise _lex_error(e) from None
    except UnexpectedToken as e:
        raise _syntax_error(e, source) from None
    try:
        return ToAST().transform(tree)
    except VisitError as e:
        if isinstance(e.orig_exc, CompileError):
            raise e.orig_exc from None
        raise


MAX_UNIT_POW = 9


def _to_int(digits):
    """Digit string -> int; anything over 19 significant digits becomes 2**64 (already out of every range),
    so int() never sees a huge string (Python's int_max_str_digits) and leading zeros cannot sneak past."""
    digits = digits.lstrip("0")
    return int(digits or "0") if len(digits) <= 19 else 2**64


def _span(meta_or_tok):
    """Position kwargs for an AST node from a Lark Meta or Token."""
    m = meta_or_tok
    if getattr(m, "empty", False):
        return {}
    end_col = m.end_column if m.end_line == m.line else m.column + 1
    return {"line": m.line, "col": m.column, "end_col": end_col}


@v_args(meta=True)
class ToAST(Transformer):
    """Each method receives the already-transformed children of one grammar rule."""

    def start(self, meta, funcs):
        return A.Program(funcs, **_span(meta))

    def func(self, meta, c):
        name, body = c
        return A.Function(str(name), body, **_span(meta))

    def block(self, meta, stmts):
        return A.Block(stmts, **_span(meta))

    # declarations and types
    def var_decl(self, meta, c):
        type_, name, init = c
        return A.VarDecl(type_, str(name), init, **_span(meta))

    def array_decl(self, meta, c):
        type_, name, size = c
        return A.ArrayDecl(type_, str(name), _to_int(size), **_span(meta))   # range checked by the checker

    def int_type(self, meta, _):
        return A.IntType(**_span(meta))

    def auto_type(self, meta, _):
        return A.AutoType(**_span(meta))

    def quantity_type(self, meta, c):
        return A.QuantityTypeSpec(c[0], **_span(meta))

    # unit expressions
    def unit_sym(self, meta, c):
        return A.UnitSym(str(c[0]), **_span(c[0]))

    def unit_one(self, meta, c):
        if c[0] != "1":
            raise CompileError("SYN003", f"only '1' may appear as a number in a unit, found '{c[0]}'",
                               c[0].line, c[0].column, len(c[0]))
        return A.UnitOne(**_span(c[0]))

    def unit_pow(self, meta, c):
        base, minus, exp = c
        n = _to_int(exp)
        if n > MAX_UNIT_POW:
            # km^99999 would make an astronomically large exact scale
            raise CompileError("UNIT007", f"unit exponent must be at most {MAX_UNIT_POW}, found '{exp}'",
                               exp.line, exp.column, len(exp))
        return A.UnitPow(base, -n if minus else n, **_span(meta))

    def unit_bin(self, meta, c):
        left, op, right = c
        return A.UnitBin(str(op), left, right, **_span(meta))

    # statements
    def assign(self, meta, c):
        return A.Assign(c[0], c[1], **_span(meta))

    def if_stmt(self, meta, c):
        return A.If(c[0], c[1], c[2], **_span(meta))

    def while_stmt(self, meta, c):
        return A.While(c[0], c[1], **_span(meta))

    def print_stmt(self, meta, c):
        return A.Print(c[0], **_span(meta))

    def return_stmt(self, meta, c):
        return A.Return(c[0], **_span(meta))

    # expressions
    def binop(self, meta, c):
        left, op, right = c
        return A.BinOp(str(op), left, right, **_span(meta))

    compare = binop

    def neg(self, meta, c):
        return A.Neg(c[1], **_span(meta))

    def index(self, meta, c):
        return A.Index(c[0], c[1], **_span(meta))

    def name(self, meta, c):
        return A.Name(str(c[0]), **_span(c[0]))

    def int_lit(self, meta, c):
        tok = c[0]
        if _to_int(tok) > INT64_MAX:
            raise CompileError("LEX003", "integer literal does not fit in 64 bits", tok.line, tok.column, len(tok))
        return A.IntLit(_to_int(tok), **_span(tok))

    def dec_lit(self, meta, c):
        tok = c[0]
        return A.DecLit(str(tok), *parse_decimal(str(tok), tok.line, tok.column), **_span(tok))
