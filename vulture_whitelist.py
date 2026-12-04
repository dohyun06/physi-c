"""Names vulture cannot see being used (run `vulture`; pyproject.toml points it here)."""

from physic import toolchain
from physic.lexer_parser import ToAST

# Lark's Transformer calls one method per grammar rule, by the rule's name (physic/grammar/physic.lark)
_ = (ToAST.var_decl, ToAST.array_decl, ToAST.int_type, ToAST.auto_type, ToAST.quantity_type, ToAST.unit_sym,
     ToAST.unit_one, ToAST.unit_pow, ToAST.unit_bin, ToAST.if_stmt, ToAST.while_stmt, ToAST.print_stmt,
     ToAST.return_stmt, ToAST.compare, ToAST.neg, ToAST.int_lit, ToAST.dec_lit)

# the e2e tests' toolchain check and their one-docker-run batch build
_ = (toolchain.available, toolchain.build_and_run_many)
