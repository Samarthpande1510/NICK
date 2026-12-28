import numpy as np
import pytest

from nick import ast as A
from nick.checker import check
from nick.evaluator import EvalError, Evaluator
from nick.format import format_source
from nick.panel import Action, random_panel
from nick.parser import ParseError, parse_one


def signal(text):
    s = parse_one(f"universe u {{ NIFTY50_PIT }}\nstrategy t on u {{ signal x = {text} }}")
    return s, s.of_type(A.Signal)[0].expr


def at(text, t, p, fast=False):
    s, e = signal(text)
    return Evaluator(s, p, fast=fast).value(e, t)


@pytest.fixture
def p():
    return random_panel(np.random.default_rng(4), T=30, S=3, gaps=0, with_actions=False)


def test_every_stock_sees_the_named_one(p):
    assert at('close of "S1"', 9, p).tolist() == [p.fields["close"][9, 1]] * 3
    assert at('close[2] of "S1"', 9, p)[0] == p.fields["close"][7, 1]
    assert at('close of "S1"[2]', 9, p)[0] == p.fields["close"][7, 1]


def test_each_stock_keeps_its_own_splits(p):
    """Splitting S1 on day 15 changes nothing in a comparison of returns or of slopes."""
    q = p.copy()
    for f in ("open", "high", "low", "close", "vwap"):
        q.fields[f][15:, 1] /= 4
    q.actions = [Action(1, 15, 4.0)]
    for fast in (False, True):
        for text in (
            'returns(close, 10) of "S1"',
            'returns(close, 10) - returns(close, 10) of "S1"',
        ):
            assert at(text, 20, q, fast) == pytest.approx(at(text, 20, p))
        got = at('rolling_slope(close, close of "S1", 12)', 20, q, fast)
        want = at('rolling_slope(close, close of "S1", 12)', 20, p)
        assert got[[0, 2]] == pytest.approx(want[[0, 2]] * 4)
        assert got[1] == pytest.approx(1)


def test_an_unknown_stock_is_an_error(p):
    with pytest.raises(EvalError, match='no prices for "NOPE"'):
        at('close of "NOPE"', 9, p)


def test_it_is_known_when_the_stocks_own_price_is_and_the_choice_is_reported():
    s, _ = signal('open of "S1" + close[1] of "S1"')
    r = check(s)
    assert str(r.signal_stamps["x"]) == "open of t"
    assert any("S1 was picked by name" in a for a in r.assumptions)


def test_layout_text_and_help():
    src = 'universe u { X }\n\nstrategy t on u {\n    signal x = (close + open) of "M&M" * 2\n}\n'
    assert format_source(src) == src
    e = parse_one(src).of_type(A.Signal)[0].expr
    assert A.pretty(e) == '(close + open) of "M&M" * 2'
    with pytest.raises(ParseError, match="double quotes"):
        parse_one("universe u { X }\nstrategy t on u { signal x = close of TCS }")
