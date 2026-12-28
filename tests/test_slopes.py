import numpy as np
import pytest

from nick import ast as A
from nick.checker import check
from nick.diagnostics import Code
from nick.evaluator import Evaluator
from nick.panel import Action, random_panel
from nick.parser import parse_one

PANEL = random_panel(np.random.default_rng(5), T=40, S=3, gaps=0.05, with_actions=False)


def signal(text):
    s = parse_one(f"universe u {{ NIFTY50_PIT }}\nstrategy t on u {{ signal x = {text} }}")
    return s, s.of_type(A.Signal)[0].expr


def at(text, t, p=PANEL):
    s, e = signal(text)
    return Evaluator(s, p).value(e, t)


def line(y, x):
    ok = ~(np.isnan(y) | np.isnan(x))
    return np.polyfit(x[ok], y[ok], 1)[0]


@pytest.mark.parametrize("j", range(3))
def test_slopes_match_numpy(j):
    y, x = PANEL.fields["close"][:, j], PANEL.fields["open"][:, j]
    assert at("slope(close, open)", 3)[j] == pytest.approx(line(y, x))
    assert at("expanding_slope(close, open)", 30)[j] == pytest.approx(line(y[:31], x[:31]))
    got = at("rolling_slope(close, open, 6)", 30)[j]
    want = y[25:31], x[25:31]
    if np.isnan(want).any():
        assert np.isnan(got)
    else:
        assert got == pytest.approx(line(*want))


def test_a_flat_x_has_no_slope():
    for text in (
        "slope(close, 0.1)",
        "expanding_slope(close, 0.1)",
        "rolling_slope(close, 0.1, 3)",
    ):
        assert np.isnan(at(text, 30)).all()


def test_two_sided_ema_is_an_ema_of_the_ema_from_the_end():
    p = random_panel(np.random.default_rng(6), T=20, S=1, gaps=0, with_actions=False)
    x, a = p.fields["close"][:, 0], 0.5
    for _ in range(2):
        for t in range(1, 20):
            x = x.copy()
            x[t] = a * x[t] + (1 - a) * x[t - 1]
        x = x[::-1]
    got = [at("two_sided_ema(close, 3)", t, p)[0] for t in range(20)]
    assert got == pytest.approx(x)


def test_a_split_does_not_move_the_slope_of_returns_or_of_prices():
    whole = random_panel(np.random.default_rng(8), T=30, S=2, gaps=0, with_actions=False)
    split = whole.copy()
    for f in ("open", "high", "low", "close", "vwap"):
        split.fields[f][15:] /= 2
    split.fields["volume"][15:] *= 2
    split.actions = [Action(0, 15, 2.0), Action(1, 15, 2.0)]
    for text, scale in [
        ("rolling_slope(close, open, 10)", 1),
        ("expanding_slope(close, open)", 1),
        ("expanding_slope(returns(close, 1), returns(open, 1))", 1),
        ("rolling_slope(close, volume, 10)", 4),
    ]:
        want = at(text, 20, whole)
        assert at(text, 20, split) * scale == pytest.approx(want), text


@pytest.mark.parametrize("text", ["slope(close, open)", "two_sided_ema(close, 5)"])
def test_whole_history_versions_are_refused(text):
    r = check(
        parse_one(
            "universe u { NIFTY50_PIT }\nstrategy t on u { entry long when "
            f"{text} > 1 execute_at price(next_open) }}"
        )
    )
    assert [d.code for d in r.errors] == [Code.E003]
    assert "expanding_slope" in r.errors[0].help or "ema(x, n)" in r.errors[0].help
    assert r.errors[0].fix is not None
