"""TAC optimizer (-O1): constant propagation and folding, int algebra, copy propagation and dead
code elimination, repeated until nothing changes (each pass can expose work for the others).
"""

import copy

from . import algebra, constprop, copyprop, dce

# Every pass preserves meaning, so stopping early is still correct; the cap only guards
# against two passes undoing each other forever.
MAX_ROUNDS = 50


def optimize(func, precision):
    """An optimized copy of func; folding uses --precision, so it is part of the input."""
    func = copy.deepcopy(func)
    for _ in range(MAX_ROUNDS):
        before = str(func)
        func = dce.run(copyprop.run(algebra.run(constprop.run(func, precision))))
        if str(func) == before:
            break
    return func
