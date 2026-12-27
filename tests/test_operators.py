import math

import numpy as np
import pytest

from nick import ast as A
from nick.evaluator import Evaluator
from nick.panel import random_panel
from nick.parser import parse_one

PRE = "universe u { NIFTY50_PIT }\nstrategy t on u {\n"
RULES = (
    "entry long when s > 0 execute_at price(next_open)\n"
    "exit when s < 0 execute_at price(next_open)\n"
    "allocate 2 stocks equally\n}\n"
)


def sig(expr: str) -> A.Expr:
    return parse_one(f"{PRE}signal s = {expr}\n{RULES}").of_type(A.Signal)[0].expr


@pytest.mark.parametrize(
    "src,shown",
    [
        ("2 ** 3", "2 ** 3"),
        ("-2 ** 2", "-(2 ** 2)"),
        ("2 ** 3 ** 2", "2 ** 3 ** 2"),
        ("(2 ** 3) ** 2", "(2 ** 3) ** 2"),
        ("2 * 3 ** 2", "2 * 3 ** 2"),
        ("close[1] ** 2", "close[1] ** 2"),
    ],
)
def test_power_precedence(src, shown):
    assert A.pretty(sig(src)) == shown


def test_power_is_right_associative():
    e = sig("2 ** 3 ** 2")
    assert isinstance(e, A.Binary) and isinstance(e.right, A.Binary)


def values(expr: str):
    s = parse_one(f"{PRE}signal s = {expr}\n{RULES}")
    p = random_panel(np.random.default_rng(1), T=10, S=3)
    ev = Evaluator(s, p)
    return p, ev.value(s.of_type(A.Signal)[0].expr, 5)


def test_power_values():
    p, v = values("close ** 2")
    assert np.allclose(v, p.fields["close"][5] ** 2)


def test_middle_is_the_median_of_three():
    p, v = values("middle(close, open, high)")
    want = np.median(np.stack([p.fields[f][5] for f in ("close", "open", "high")]), axis=0)
    assert np.allclose(v, want)


def test_between_is_inclusive():
    _, v = values("between(close, close, close + 1)")
    assert (v == 1.0).all()
    _, v = values("between(close, close + 1, close + 2)")
    assert (v == 0.0).all()


def test_middle_of_missing_is_missing():
    _, v = values("middle(close[100], open, high)")
    assert all(math.isnan(x) for x in v)
