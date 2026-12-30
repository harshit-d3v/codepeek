import ast

import sympy
from sympy import Poly, sqrt, symbols
from sympy.physics.mechanics.linearize import permutation_matrix
from sympy.polys.polyerrors import DomainError
from sympy.utilities.misc import strlines

print(sympy.__file__)
x, y = symbols("x y")
p = Poly(x * y, x, y, domain="ZZ")
a = sqrt(2)


def check(label, fn, expected):
    try:
        val = fn()
    except (SyntaxError, ValueError, IndexError, DomainError) as e:
        val = type(e)
    print(label, "PASS" if val == expected else "FAIL", repr(val))


s = r"ab\cd"
check("31976", lambda: ast.literal_eval(strlines(s, 6)), s)
check("31973", lambda: permutation_matrix([x, y], [x, y, x]), ValueError)
for form in [{x: a}, (a,), [a]]:
    check("31860 " + type(form).__name__, lambda form=form: p.eval(form, auto=False), DomainError)
