import numpy as np

from nick import ast as A
from nick.avail import Avail, Phase
from nick.checker import check
from nick.diagnostics import Code
from nick.evaluator import Evaluator
from nick.panel import random_panel
from nick.parser import parse_one

PANEL = random_panel(np.random.default_rng(5), T=40, S=3, gaps=0, with_actions=False)


def strategy(event):
    return parse_one(
        "universe u { NIFTY50_PIT }\nstrategy t on u {\n"
        "signal atr = average_true_range(high, low, close, 5)\n"
        f"entry long when atr > 1 execute_at price({event})\n"
        "allocate 1 stocks equally\n}\n"
    )


def wilder(high, low, close, n):
    before = np.concatenate([[np.nan], close[:-1]])
    tr = np.maximum(high - low, np.maximum(abs(high - before), abs(low - before)))
    out = np.full(len(close), np.nan)
    out[n] = tr[1 : n + 1].mean()
    for t in range(n + 1, len(close)):
        out[t] = (out[t - 1] * (n - 1) + tr[t]) / n
    return out


def test_it_is_wilders_average_of_the_true_range():
    s = strategy("next_open")
    ev = Evaluator(s, PANEL)
    got = np.array([ev.value(s.of_type(A.Signal)[0].expr, t) for t in range(PANEL.T)])
    f = PANEL.fields
    for j in range(PANEL.S):
        want = wilder(f["high"][:, j], f["low"][:, j], f["close"][:, j], 5)
        np.testing.assert_allclose(got[:, j], want, rtol=1e-12)


def test_it_is_known_at_the_close_so_it_cannot_trade_there():
    r = check(strategy("next_open"))
    assert r.ok
    assert r.signal_stamps["atr"] == Avail.at(0, Phase.CLOSE)
    assert {d.code for d in check(strategy("close")).errors} == {Code.E001}
