"""Lexing and parsing with Lark (LALR), plus the parse tree -> AST transform."""

import re
from pathlib import Path

from lark import Lark, Transformer, v_args
from lark.exceptions import UnexpectedCharacters, UnexpectedToken, VisitError
from lark.lexer import PatternStr

from . import ast_nodes as A
from .decimal_lit import parse_decimal
from .errors import CompileError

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


def _syntax_error(e):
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
    return CompileError("SYN002", f"expected {want} but found {_short(tok)!r}", tok.line, tok.column, len(tok))


_COMMENTS = re.compile(r"//[^\n]*|/\*.*?\*/|/\*", re.DOTALL)


def _check_comments(source):
    """Without this, an unclosed /* lexes as '/' '*' and surfaces as a confusing SyntaxError.
    Scanning comments in order keeps a /* inside a // comment from counting."""
    for m in _COMMENTS.finditer(source):
        if m.group() == "/*":
            line = source.count("\n", 0, m.start()) + 1
            col = m.start() - (source.rfind("\n", 0, m.start()) + 1) + 1
            raise CompileError("LEX002", "unterminated /* comment", line, col, 2)


def _check_not_empty(source):
    """A file with no code at all (empty, blank, or only comments) is a parser concern, not a lexical one."""
    if not _COMMENTS.sub(" ", source).strip(" \t\f\r\n"):   # the grammar's WS only, not Unicode spaces
        raise CompileError("SYN004", "empty program: the file contains no code")


def tokens(source):
    """Token list for --emit=tokens (comments and whitespace already dropped; an empty file has none)."""
    _check_comments(source)
    try:
        return list(_parser.lex(source))
    except UnexpectedCharacters as e:
        raise _lex_error(e) from None


def parse(source):
    """Source text -> A.Program. Raises CompileError (LexError / SyntaxError)."""
    _check_comments(source)
    _check_not_empty(source)
    try:
        tree = _parser.parse(source)
    except UnexpectedCharacters as e:
        raise _lex_error(e) from None
    except UnexpectedToken as e:
        raise _syntax_error(e) from None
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
