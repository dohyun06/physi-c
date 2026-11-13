"""Command line driver: runs the phases in order and stops at --emit."""

import argparse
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
    return 0


def main(argv=None, out=sys.stdout, err=sys.stderr, stdin=sys.stdin):
    args = build_arg_parser().parse_args(argv)
    try:
        with open(args.source, encoding="utf-8") as f:
            source = f.read()
    except OSError as e:
        print(f"Error: cannot read {args.source}: {e.strerror}", file=err)
        return 1
    try:
        return compile_source(source, args, out, err, stdin)
    except typo.Stop:
        return 1
    except CompileError as e:
        print(e.format(source), file=err)
        return 1
