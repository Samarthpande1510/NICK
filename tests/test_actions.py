import sys
from datetime import date, timedelta
from types import SimpleNamespace

import numpy as np
import polars as pl
import pytest

from nick.data.actions import work_out
from nick.data.adjust import CorporateAction, cumulative_factor
from nick.data.nifty import EVENT_SCHEMA, _actions_frame, _from_yahoo, demergers

D = [date(2024, 1, 1) + timedelta(days=i) for i in range(30)]


def prices(close, open_=None, sym="A", dates=D):
    return pl.DataFrame(
        {
            "date": dates[: len(close)],
            "symbol": sym,
            "open": [float(x) for x in (open_ or close)],
            "close": [float(x) for x in close],
        }
    )


def events(*rows):
    cols = list(EVENT_SCHEMA)
    return pl.DataFrame(
        [dict(zip(cols, ("A", d, kind, None, r, c), strict=True)) for d, kind, r, c in rows],
        schema=EVENT_SCHEMA,
    )


def yahoo_actions(*rows):
    return _actions_frame([CorporateAction("A", d, k, v) for d, k, v in rows])


def run(p, acts=(), ev=(), yahoo=None):
    out, problems = work_out(p, p if yahoo is None else yahoo, yahoo_actions(*acts), events(*ev))
    return [(a.ex_date, a.kind, a.value) for a in out], problems


def test_bonus_yahoo_left_out_is_added_to_the_split():
    p = prices([1000] * 10 + [100] * 10)
    split = (D[10], "split", 2.0)
    bonus = (D[10], "bonus", 5.0, None)
    assert run(p, [split], [bonus]) == ([(D[10], "split", 10.0)], [])


def test_bonus_yahoo_did_list_is_not_counted_twice():
    p = prices([1000] * 10 + [100] * 10)
    got, problems = run(p, [(D[10], "split", 10.0)], [(D[10], "bonus", 5.0, None)])
    assert got == [(D[10], "split", 10.0)] and not problems


def test_split_with_a_wrong_date_moves_to_the_real_day():
    p = prices([100] * 10 + [50] * 10)
    assert run(p, [(D[8], "split", 2.0)])[0] == [(D[10], "split", 2.0)]


def test_split_that_never_happened_is_reported():
    got, problems = run(prices([100] * 20), [(D[10], "split", 2.0)])
    assert got == []
    assert problems == [f"A {D[10]}: a listed split of 2 isn't in the price"]


def test_dividends_go_back_to_what_was_paid():
    p = prices([1000] * 10 + [100] * 10)
    acts = [(D[3], "dividend", 7.2), (D[10], "split", 2.0), (D[15], "dividend", 3.1)]
    got, _ = run(p, acts, [(D[10], "bonus", 5.0, None)])
    assert [v for _, k, v in got if k == "dividend"] == [36.0, 3.1]


def test_dividends_already_as_paid_stay():
    p = prices([100] * 10 + [95] * 10)
    rights = (D[10], "rights", 0.25, 60.0)
    paid = [(D[3], "dividend", 10.0), (D[6], "dividend", 6.0)]
    got, _ = run(p, paid, [rights])
    assert [v for _, k, v in got if k == "dividend"] == [10.0, 6.0]
    shrunk = [(d, k, v * 92 / 100) for d, k, v in paid]
    got, _ = run(p, shrunk, [rights])
    assert [v for _, k, v in got if k == "dividend"] == pytest.approx([10.0, 6.0])


def test_listed_dividends_replace_yahoos():
    paid = [(D[3], "dividend", 5.0), (D[6], "dividend", 7.0), (D[9], "dividend", 2.0)]
    listed = [
        (D[6], "dividend", None, 0.0),
        (D[9], "dividend", None, 3.0),
        (D[12], "dividend", None, 4.0),
        (date(2023, 1, 1), "dividend", None, 9.0),
    ]
    got, problems = run(prices([100] * 20), paid, listed)
    assert got == [(D[3], "dividend", 5.0), (D[9], "dividend", 3.0), (D[12], "dividend", 4.0)]
    assert problems == []


def test_rights_are_worth_the_price_minus_the_offer():
    got, _ = run(prices([100] * 10 + [92] * 10), ev=[(D[10], "rights", 0.25, 60.0)])
    assert got == [(D[10], "rights", 8.0)]


def test_demerger_uses_the_open_or_the_listed_value():
    p = prices([100] * 10 + [70] * 10, [100] * 10 + [60] + [70] * 9)
    assert run(p, ev=[(D[10], "demerger", None, None)])[0] == [(D[10], "demerger", 40.0)]
    assert run(p, ev=[(D[10], "demerger", None, 35.0)])[0] == [(D[10], "demerger", 35.0)]
    rise = prices([100] * 10 + [110] * 10)
    got, problems = run(rise, ev=[(D[10], "demerger", None, None)])
    assert got == [] and "didn't fall" in problems[0]


def test_a_level_change_nobody_explains_is_reported():
    p = prices([130] * 15 + [100] * 15)
    yahoo = prices([100] * 30)
    assert "cause unknown" in run(p, yahoo=yahoo)[1][0]
    assert run(p, ev=[(D[15], "demerger", None, None)], yahoo=yahoo)[1] == []
    stale = prices([100] * 14 + [104] + [100] * 15)
    assert run(prices([100] * 30), yahoo=stale)[1] == []


def test_actions_before_the_first_price_are_left_out():
    p = prices([50] * 10)
    early = D[0] - timedelta(days=9)
    assert run(p, [(early, "split", 2.0)], [(early, "bonus", 2.0, None)]) == ([], [])


def test_demerger_in_yahoo_prices_needs_a_real_fall():
    ev = events((D[10], "demerger", None, None))
    assert demergers(prices([100] * 10 + [99] * 5), ev) == []
    got = demergers(prices([100] * 10 + [60] * 5), ev)
    assert got == [CorporateAction("A", D[10], "demerger", 40.0)]


def test_factor_uses_the_last_price_when_yesterday_is_missing():
    raw = np.array([100.0, np.nan, 98.0])
    c = cumulative_factor(raw, D[:3], [CorporateAction("A", D[2], "dividend", 2.0)])
    assert c[2] == pytest.approx(100 / 98)


def test_yahoo_dividends_are_undone_for_later_splits(monkeypatch):
    pd = pytest.importorskip("pandas")
    cols = {c: [50.0] * 4 for c in ("Open", "High", "Low", "Close", "Volume")}
    cols |= {"Stock Splits": [0, 0, 2.0, 0], "Dividends": [1.5, 0, 1.0, 0.7]}
    h = pd.DataFrame(cols, index=pd.to_datetime(D[:4]))
    fake = SimpleNamespace(Ticker=lambda s: SimpleNamespace(history=lambda **k: h))
    monkeypatch.setitem(sys.modules, "yfinance", fake)
    df, acts = _from_yahoo("A", D[0], None)
    assert df["close"].to_list() == [100, 100, 50, 50]
    assert [a.value for a in acts if a.kind == "dividend"] == [3.0, 2.0, 0.7]
