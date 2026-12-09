"""Typo correction for undeclared names and unknown units (M4).

On such an error we list close spellings (edit distance <= 2), decide for each one whether it
fits by re-running the checker with it substituted, and let the user (or --auto-fix) pick one.
Then semantic analysis restarts from the pristine AST with every chosen fix applied.
"""

import copy
from dataclasses import dataclass, fields

from .. import ast_nodes as A
from ..errors import CompileError
from ..units import BASE_NAMES, PREFIXES, UNITS, QuantityType, format_display
from . import checker

MAX_DISTANCE = 2
MAX_SHOWN = 8
MAX_ROUNDS = 20
# a too-large unit exponent leaves no type to test a unit candidate against, so it is not the candidate's fault
# (literal range errors SEM013-015 are skipped altogether in a trial run, see checker.Checker)
VALUE_ERRORS = {"UNIT007"}


class Stop(Exception):
    """Compilation ends with exit code 2; everything has already been printed."""


def edit_distance(a, b):
    """Levenshtein distance with insert / delete / substitute, each costing 1."""
    # d[i][j] = distance between a[:i] and b[:j]:
    #   d[i][j] = min(d[i-1][j] + 1, d[i][j-1] + 1, d[i-1][j-1] + (a[i-1] != b[j-1]))
    #   (delete a[i-1], insert b[j-1], substitute or keep), with d[i][0] = i and d[0][j] = j.
    d = [[i + j if i * j == 0 else 0 for j in range(len(b) + 1)] for i in range(len(a) + 1)]
    for i in range(1, len(a) + 1):
        for j in range(1, len(b) + 1):
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + (a[i - 1] != b[j - 1]))
    return d[len(a)][len(b)]


def all_unit_symbols():
    """symbol -> True for whole-table units, False for prefix+unit combinations."""
    out = {p + u: False for p in PREFIXES for u in UNITS}
    out.update({u: True for u in UNITS})
    return out


@dataclass
class Fix:
    kind: str
    line: int
    col: int
    text: str


@dataclass
class Option:
    text: str
    info: str          # type of the variable, or SI meaning of the unit
    distance: int
    whole: bool        # units only: a table symbol rather than prefix+unit
    reason: str        # None when the dimension matches
    site: object

    def fix(self):
        return Fix(self.site.kind, self.site.line, self.site.col, self.text)


def apply_fixes(pristine, fixes):
    """Deep copy of the pristine AST with each fix written into the node at its position."""
    prog = copy.deepcopy(pristine)
    for node in _walk(prog):
        for f in fixes:
            if (node.line, node.col) != (f.line, f.col):
                continue
            if f.kind == "name" and isinstance(node, A.Name):
                node.id = f.text
            elif f.kind == "unit" and isinstance(node, A.UnitSym):
                node.symbol = f.text
    return prog


def _walk(node):
    if isinstance(node, list):
        for n in node:
            yield from _walk(n)
    elif isinstance(node, A.Node):
        yield node
        for f in fields(node):
            yield from _walk(getattr(node, f.name))


def _unit_meaning(symbol):
    """'mm' -> '1/1000 m', 'min' -> '60 s', 'N' -> 'm*kg/s^2': the unit in SI base units."""
    prefix, unit = (symbol[0], symbol[1:]) if symbol not in UNITS else ("", symbol)
    q = QuantityType.from_symbol(prefix, unit)
    base = format_display(tuple(("", n, e) for n, e in zip(BASE_NAMES, q.dimension) if e))
    return base if q.scale == 1 else f"{q.scale} {base}"


def _candidates(site):
    """(text, info, distance, whole) for every spelling within MAX_DISTANCE."""
    if site.kind == "name":
        pool = {name: (f"{s.type}[{s.array_size}]" if s.array_size is not None else str(s.type), True)
                for name, s in site.candidates.items()}
    else:
        pool = {sym: (_unit_meaning(sym), whole) for sym, whole in all_unit_symbols().items()}
    out = []
    for text, (info, whole) in pool.items():
        dist = edit_distance(site.wrong, text)
        if dist <= MAX_DISTANCE:
            out.append((text, info, dist, whole))
    return out


def _trial(pristine, fixes, error):
    """Check the AST with `fixes` applied. Returns None if it fits, else the reason it does not.

    It fits when checking succeeds or the first error is outside the statement that had the typo
    (a later, unrelated error), is itself another typo, or is UNIT007 (VALUE_ERRORS): this candidate cannot be
    blamed for any of those. Literal range errors are skipped in the trial, so the candidate's type errors show."""
    try:
        checker.check(apply_fixes(pristine, fixes), trial=True)
        return None
    except CompileError as e:
        if getattr(e, "typo", None) is not None or e.code in VALUE_ERRORS or not _same_stmt(e, error):
            return None
        return e.message


def _same_stmt(a, b):
    sa, sb = getattr(a, "stmt", None), getattr(b, "stmt", None)
    return sa is not None and sb is not None and (sa.line, sa.col) == (sb.line, sb.col)


def rank(pristine, fixes, error):
    """Candidates for error.typo, best first: dimension matches, then distance, whole units, name."""
    site = error.typo
    options = []
    for text, info, dist, whole in _candidates(site):
        reason = _trial(pristine, fixes + [Fix(site.kind, site.line, site.col, text)], error)
        options.append(Option(text, info, dist, whole, reason, site))
    options.sort(key=lambda o: (o.reason is not None, o.distance, not o.whole, o.text))
    return options[:MAX_SHOWN]


def format_menu(options, with_cancel):
    width = max(len(o.text) for o in options)
    info_width = max(len(o.info) for o in options)
    lines = ["Did you mean:"]
    for i, o in enumerate(options, 1):
        # ASCII '<-' so a Windows console with a legacy code page can always print it
        verdict = "<- dimension matches" if o.reason is None else f"(mismatch: {o.reason})"
        lines.append(f"  [{i}] {o.text:<{width}} : {o.info:<{info_width}}  {verdict}".rstrip())
    if with_cancel:
        lines.append("  [0] cancel compilation")
    return "\n".join(lines)


def _ask(options, stdin, err):
    """Read a menu number. Returns the chosen Option, or None for 0 / end of input."""
    while True:
        print("> ", end="", file=err, flush=True)
        line = stdin.readline()
        if not line:
            return None
        text = line.strip()
        # isdecimal, not isdigit: '²' is a digit but int() rejects it
        if text.isdecimal() and int(text) <= len(options):
            return options[int(text) - 1] if int(text) else None


def _choose(error, options, mode, args, source, stdin, err):
    """Return the Option to apply, or raise Stop after printing the error."""
    if mode == "auto" and options[0].reason is None:
        o = options[0]
        print(f"auto-fix: '{error.typo.wrong}' -> '{o.text}' (line {o.site.line}, col {o.site.col})", file=err)
        return o
    print(error.format(args.source, source if args.context else None), file=err)
    print(format_menu(options, with_cancel=mode == "interactive"), file=err)
    if mode != "interactive":
        raise Stop
    choice = _ask(options, stdin, err)
    if choice is None:
        print(CompileError("DRV005", "compilation aborted by user").format(args.source), file=err)
        raise Stop
    return choice


def check_with_fixes(program, args, source, stdin, err):
    """checker.check with typo correction. Returns (program, warnings) or raises Stop/CompileError."""
    if args.auto_fix:
        mode = "auto"
    elif args.no_interactive or not stdin.isatty():
        # pipes and CI never block on a prompt
        mode = "batch"
    else:
        mode = "interactive"
    pristine = copy.deepcopy(program)   # the checker mutates the AST (ty, Convert nodes)
    fixes = []
    # one more round than fixes, so the check after the last allowed fix still runs
    for _ in range(MAX_ROUNDS + 1):
        try:
            return checker.check(apply_fixes(pristine, fixes))
        except CompileError as e:
            if getattr(e, "typo", None) is None:
                raise
            if len(fixes) == MAX_ROUNDS:
                break
            options = rank(pristine, fixes, e)
            if not options:
                raise
            fixes.append(_choose(e, options, mode, args, source, stdin, err).fix())
    raise CompileError("SEM012", f"gave up after {MAX_ROUNDS} typo fixes")
