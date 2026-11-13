"""TAC optimizer (-O1): constant propagation and folding, int algebra, copy propagation and dead
code elimination, repeated until nothing changes (each pass can expose work for the others).
"""

import copy

from . import algebra, constprop, copyprop, dce


def optimize(func, precision):
    """An optimized copy of func; folding uses --precision, so it is part of the input."""
    func = copy.deepcopy(func)
    while True:
        before = str(func)
        func = dce.run(copyprop.run(algebra.run(constprop.run(func, precision))))
        if str(func) == before:
            return func
