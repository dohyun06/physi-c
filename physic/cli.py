"""Command line driver: runs the phases in order and stops at --emit."""

import argparse
import os
import sys

from . import ast_nodes, lexer_parser, opt, toolchain
from .codegen import x86_64
from .errors import CompileError
from .ir import tac
from .semantic import sigfigs, typo

EMITS = ["tokens", "ast", "typed-ast", "tac", "opt-tac", "asm"]


def build_arg_parser():
    p = argparse.ArgumentParser(prog="physic", description="Physi-C compiler")
    p.add_argument("source")
    p.add_argument("-o", dest="output", default="a.out")
    p.add_argument("--emit", choices=EMITS, help="print the output of one phase and stop")
    p.add_argument("-O0", dest="opt", action="store_const", const=0, default=1)
    p.add_argument("-O1", dest="opt", action="store_const", const=1)
    p.add_argument("--sigfigs", choices=["on", "off"], default="on")
    p.add_argument("--precision", type=int, default=14)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--auto-fix", action="store_true")
    mode.add_argument("--no-interactive", action="store_true")
    return p


def compile_source(source, args, out=sys.stdout, err=sys.stderr, stdin=sys.stdin):
    """Run phases up to args.emit. Returns the exit code."""
    try:
        return _compile(source, args, out, err, stdin)
    except RecursionError:
        # the AST passes recurse; thousands of nested '-' or 'if' exhaust Python's stack
        raise CompileError("Error", "program is nested too deeply") from None


def _compile(source, args, out, err, stdin):
    if not 1 <= args.precision <= 18:
        # coefficients are int64 (~18 decimal digits), so wider precision cannot be represented
        raise CompileError("Error", f"--precision must be between 1 and 18, got {args.precision}")

    if args.emit == "tokens":
        for tok in lexer_parser.tokens(source):
            print(f"{tok.line}:{tok.column} {tok.type} {str(tok)!r}", file=out)
        return 0

    program = lexer_parser.parse(source)
    if args.emit == "ast":
        print(ast_nodes.dump(program), file=out)
        return 0

    program, warnings = typo.check_with_fixes(program, args, source, stdin, err)
    # the ambiguity warning is about significant figures, so --sigfigs=off silences it
    warnings += sigfigs.annotate(program, warn=args.sigfigs == "on")
    for w in warnings:
        print(w.format(source), file=err)
    if args.emit == "typed-ast":
        print(ast_nodes.dump(program), file=out)
        return 0

    func = tac.build(program, sigfigs=args.sigfigs == "on")
    if args.emit == "tac":
        print(func, file=out)
        return 0

    if args.opt:
        func = opt.optimize(func, args.precision)
    if args.emit == "opt-tac":     # with -O0 this is the unoptimized TAC
        print(func, file=out)
        return 0

    asm = x86_64.generate(func, args.precision)
    if args.emit == "asm":
        print(asm, file=out, end="")
        return 0
    try:
        toolchain.assemble_and_link(asm, args.output)
    except toolchain.ToolchainError as e:
        raise CompileError("Error", str(e))
    except OSError as e:
        raise CompileError("Error", f"cannot write '{args.output}': {_reason(e)}")
    return 0


def _reason(e):
    """OSError -> a short lowercase reason (strerror differs by OS, e.g. a directory is 'Permission denied' on Windows)."""
    if isinstance(e, FileNotFoundError):
        return "no such file or directory"
    if isinstance(e, IsADirectoryError):
        return "is a directory"
    if isinstance(e, (NotADirectoryError, FileExistsError)):   # mkdir hits a file on the way
        return "not a directory"
    return (e.strerror or str(e)).lower()


def read_source(path):
    """Source text of path. Raises CompileError for anything that is not a readable UTF-8 file."""
    if os.path.isdir(path):
        raise CompileError("Error", f"cannot read '{path}': is a directory")
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except UnicodeDecodeError as e:
        raise CompileError("Error", f"cannot read '{path}': not a UTF-8 text file (invalid byte at offset {e.start})")
    except OSError as e:
        raise CompileError("Error", f"cannot read '{path}': {_reason(e)}")


def main(argv=None, out=sys.stdout, err=sys.stderr, stdin=sys.stdin):
    args = build_arg_parser().parse_args(argv)
    try:
        source = read_source(args.source)
    except CompileError as e:
        print(e.format(""), file=err)
        return 1
    return run_source(source, args, out, err, stdin)


def run_source(source, args, out=sys.stdout, err=sys.stderr, stdin=sys.stdin):
    """compile_source with every compile error printed to err -> exit code (0 or 1)."""
    try:
        return compile_source(source, args, out, err, stdin)
    except typo.Stop:
        return 1
    except CompileError as e:
        print(e.format(source), file=err)
        return 1
