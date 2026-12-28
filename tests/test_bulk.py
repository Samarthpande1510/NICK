"""The fast way of working out formulas gives exactly the reference evaluator's numbers."""

import numpy as np
import pytest
from hypothesis import given, settings

from nick import ast as A
from nick.catalog import Environment
from nick.evaluator import EvalError, Evaluator
from nick.panel import random_panel
from nick.parser import parse_one
from test_soundness import WEEKENDS, strategies

PANEL = random_panel(np.random.default_rng(9), T=60, S=5, gaps=0.08)

FORMULAS = [
    "sma(close, 7)",
    "wma(close, 7)",
    "ema(close, 7)",
    "relative_strength_index(close, 7)",
    "average_true_range(high, low, close, 7)",
    "rolling_sum(volume, 7)",
    "rolling_std(close, 7)",
    "rolling_std(close, 1)",
    "rolling_min(low, 7)",
    "rolling_max(high, 7)",
    "rolling_zscore(close, 7)",
    "rolling_rank(close, 7)",
    "rolling_slope(close, volume, 7)",
    "rolling_slope(close, open, 7)",
    "rolling_slope(close, 1, 7)",
    "sma(close, 100)",
    "returns(close, 3)",
    "log_returns(close, 3)",
    "momentum(close, 3)",
    "ffill(close)",
    "if_missing(close, open)",
    "cumsum(returns(close, 1))",
    "cummax(close)",
    "cummin(close)",
    "sqrt(volume) * close[2] / open",
    "rank(returns(close, 5))",
    "clip(returns(close, 5), -0.01, 0.01)",
]
RULES = [
    "crosses_above(close, sma(close, 5))",
    "crosses_below(close, sma(close, 5))",
    "climbing(close, 3)",
    "dropping(close, 3)",
    "between(close, low, high)",
    "top(returns(close, 5), 2)",
    "bottom(returns(close, 5), 2)",
    "bars_since(close > open) > 2",
    "not (close > open) and volume > sma(volume, 5)",
]


def formula(text, rule=False):
    signal = "" if rule else f"signal x = {text}\n"
    s = parse_one(
        "universe u { NIFTY50_PIT }\nstrategy t on u {\n"
        f"{signal}entry long when {text if rule else 'x > 0'} execute_at price(next_open)\n"
        "allocate 1 stocks equally best by 1\nassume { cost 0%  cash earns 0% }\n}\n"
    )
    return s, s.of_type(A.Rule)[0].cond if rule else s.of_type(A.Signal)[0].expr


def value(ev, e, t):
    try:
        return ev.value(e, t)
    except (EvalError, RecursionError) as x:
        return type(x)


def check(s, exprs, p):
    slow, fast = Evaluator(s, p, Environment()), Evaluator(s, p, Environment(), fast=True)
    for e in exprs:
        for t in range(p.T):
            want, got = value(slow, e, t), value(fast, e, t)
            if isinstance(want, type):
                assert got is want
            else:
                assert np.array_equal(got, want, equal_nan=True), (A.pretty(e), t)


@pytest.mark.parametrize("text", FORMULAS + RULES)
def test_each_formula_is_the_same_and_is_covered(text):
    s, e = formula(text, text in RULES)
    check(s, [e], PANEL)
    assert Evaluator(s, PANEL, fast=True)._bulk.table(e) is not None


@given(strategies())
@settings(max_examples=150, deadline=None)
def test_random_strategies_are_the_same(s):
    exprs = [x.expr for x in s.of_type(A.Signal)] + [r.cond for r in s.of_type(A.Rule)]
    check(s, exprs, PANEL)
    check(s, exprs, WEEKENDS)
