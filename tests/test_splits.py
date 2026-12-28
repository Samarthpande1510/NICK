from pathlib import Path

import numpy as np
import pytest

from nick import ast as A
from nick.engine import Backtest
from nick.evaluator import Evaluator
from nick.panel import Action, random_panel
from nick.parser import parse_one

CLEAN = sorted((Path(__file__).resolve().parent.parent / "corpus/clean").glob("*.nick"))
PRICES = ("open", "high", "low", "close", "vwap")

FORMULAS = [
    "sma(close, 5)",
    "close > sma(close, 5)",
    "close[3]",
    "close[3] > 100",
    "bars_since(close > 100)",
    "crosses_above(close, 100)",
    "ema(log(close), 4)",
    "ema(close, 4) / close",
    "relative_strength_index(close, 5)",
    "average_true_range(high, low, close, 5)",
    "rank(momentum(close, 5))",
    "rank(returns(close, 5))",
    "top(close[2], 2)",
    "sma(volume, 5)",
    "volume > 2 * sma(volume, 5)",
    "sma(close * volume, 5)",
    "inverse_volatility(rolling_std(close, 5))",
    "sqrt(close[4])",
    "close[4] ** 2",
    "close[4] + 1",
    "if(close > close[1], close[2], open[2])",
    "if(close[2] > 100, 1, 0)",
    "close[2] > 0 and volume[2] > 0",
    "max(close[2], 0)",
    "clip(close[2], 90, 110)",
    "between(close[2], low[3], high[3])",
    "cummax(close)",
    "resample(close, 'W', 'last')",
    "cs_demean(close[2])",
    "magnitude(close - close[6])",
]


def seen_from(panel, t):
    q = panel.copy()
    price, shares = np.ones((panel.T, panel.S)), np.ones((panel.T, panel.S))
    for a in panel.actions:
        if a.ex_bar <= t:
            price[: a.ex_bar, a.symbol] /= a.ratio
            shares[: a.ex_bar, a.symbol] *= a.ratio if a.split is None else a.split
    for name in PRICES:
        q.fields[name] = q.fields[name] * price
    q.fields["volume"] = q.fields["volume"] * shares
    q.actions = []
    return q


def market(T=50):
    p = random_panel(np.random.default_rng(3), T=T, S=5)
    p.symbols[3] = "HDFCBANK"  # one of the clean strategies looks at it
    p.actions = [
        Action(0, 12, 2.0),
        Action(1, 20, 1.03, 1.0),
        Action(1, 30, 5.0),
        Action(2, 30, 0.5),
        Action(0, 41, 1.02, 1.0),
    ]
    return p


def assert_same(expr, s, p, bars):
    ev = Evaluator(s, p)
    for t in bars:
        want = Evaluator(s, seen_from(p, t)).value(expr, t)
        np.testing.assert_allclose(ev.value(expr, t), want, rtol=1e-9, atol=1e-9)


@pytest.mark.parametrize("formula", FORMULAS)
def test_past_prices_are_seen_in_todays_shares(formula):
    s = parse_one(
        "universe u { NIFTY50_PIT }\nstrategy t on u {\n"
        f"signal x = {formula.replace(chr(39), chr(34))}\n"
        "entry long when x > 0 execute_at price(next_open)\nallocate 1 stocks equally\n}\n"
    )
    assert_same(s.of_type(A.Signal)[0].expr, s, market(), range(8, 50, 3))


@pytest.mark.parametrize("path", CLEAN, ids=lambda p: p.stem)
def test_clean_strategies_see_todays_shares(path):
    s = parse_one(path.read_text())
    for r in s.of_type(A.Rule):
        if not {"entry_price", "pnl", "bars_held"} & {
            e.ident for e in A.walk(r.cond) if isinstance(e, A.Name)
        }:
            assert_same(r.cond, s, market(80), range(55, 80, 6))


def test_a_split_does_not_change_the_trades():
    s = parse_one(
        "universe u { NIFTY50_PIT }\nstrategy t on u {\n"
        "entry long when close > sma(close, 10) execute_at price(next_open)\n"
        "exit when close < sma(close, 10) execute_at price(next_open)\n"
        "allocate 1 stocks equally\n}\n"
    )
    p = random_panel(np.random.default_rng(3), T=100, S=1, with_actions=False, gaps=0)
    p.member[:] = True
    q = p.copy()
    for name in PRICES:
        q.fields[name][60:] /= 5
    q.actions = [Action(0, 60, 5.0)]
    a, b = Backtest(s, p).run(), Backtest(s, q).run()
    assert [(t.entry_date, t.exit_date) for t in a.trades] == [
        (t.entry_date, t.exit_date) for t in b.trades
    ]
    np.testing.assert_allclose(a.equity, b.equity, rtol=1e-4)
