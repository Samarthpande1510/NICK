from datetime import date, timedelta

import numpy as np
import polars as pl
import pytest

from nick.data.adjust import (
    CorporateAction,
    back_adjusted,
    cumulative_factor,
    pit_window,
    unadjust_splits,
)
from nick.data.nifty import (
    Dataset,
    load,
    membership_from_changes,
    parse_constituents,
    save,
    to_panel,
    validate,
)

D = [date(2024, 1, 1) + timedelta(days=i) for i in range(6)]


def test_unadjust_splits_restores_traded_prices():
    yahoo = np.array([50.0, 51, 52, 53, 54, 55])
    raw = unadjust_splits(yahoo, D, [(D[3], 2.0)])
    assert raw.tolist() == [100, 102, 104, 53, 54, 55]


def test_factor_only_uses_past_actions():
    raw = np.array([100.0, 102, 104, 53, 54, 55])
    c = cumulative_factor(raw, D, [CorporateAction("X", D[3], "split", 2.0)])
    assert c.tolist() == [1, 1, 1, 2, 2, 2]
    assert pit_window(raw, c, 2, 3).tolist() == [100, 102, 104]
    assert pit_window(raw, c, 4, 3).tolist() == [52, 53, 54]


def test_back_adjusted_differs_from_point_in_time():
    raw = np.array([100.0, 102, 104, 53, 54, 55])
    c = cumulative_factor(raw, D, [CorporateAction("X", D[3], "split", 2.0)])
    assert back_adjusted(raw, c)[0] == 50
    assert pit_window(raw, c, 0, 1)[0] == 100


def test_dividend_ratio_uses_previous_close():
    raw = np.array([100.0, 100, 98, 98, 98, 98])
    c = cumulative_factor(raw, D, [CorporateAction("X", D[2], "dividend", 2.0)])
    assert c[2] == pytest.approx(100 / 98)
    assert c[1] == 1
    assert (
        cumulative_factor(
            raw, D, [CorporateAction("X", D[2], "dividend", 2.0)], total_return=False
        )[2]
        == 1
    )


def test_action_on_holiday_applies_next_bar():
    dates = [D[0], D[1], D[3]]
    c = cumulative_factor(
        np.array([10.0, 10, 5]), dates, [CorporateAction("X", D[2], "split", 2.0)]
    )
    assert c.tolist() == [1, 1, 2]


def test_parse_constituents():
    text = "Company Name,Industry,Symbol,Series,ISIN Code\nA Ltd,X,AAA,EQ,1\nB Ltd,Y,BBB,EQ,2\n"
    assert parse_constituents(text) == ["AAA", "BBB"]


def test_membership_from_changes():
    changes = pl.DataFrame(
        {"date": [date(2020, 1, 1), date(2022, 1, 1)], "added": ["C", "D"], "removed": ["A", "C"]}
    )
    m = membership_from_changes(["B", "D"], changes, date(2015, 1, 1))
    got = {(r["symbol"], r["start"], r["end"]) for r in m.iter_rows(named=True)}
    assert got == {
        ("A", date(2015, 1, 1), date(2020, 1, 1)),
        ("B", date(2015, 1, 1), None),
        ("C", date(2020, 1, 1), date(2022, 1, 1)),
        ("D", date(2022, 1, 1), None),
    }
    later = membership_from_changes(["B", "D"], changes, date(2021, 1, 1))
    got = {(r["symbol"], r["start"], r["end"]) for r in later.iter_rows(named=True)}
    assert got == {
        ("B", date(2021, 1, 1), None),
        ("C", date(2021, 1, 1), date(2022, 1, 1)),
        ("D", date(2022, 1, 1), None),
    }


def _ds() -> Dataset:
    prices = pl.DataFrame(
        {
            "date": D[:3] * 2,
            "symbol": ["A"] * 3 + ["B"] * 3,
            "open": [10.0, 11, 12, 20, 21, 10],
            "high": [11.0, 12, 13, 21, 22, 11],
            "low": [9.0, 10, 11, 19, 20, 9],
            "close": [10.5, 11.5, 12.5, 20.5, 21.5, 10.5],
            "volume": [100.0, 200, 300, 400, 500, 600],
        }
    )
    actions = pl.DataFrame(
        {"symbol": ["B"], "ex_date": [D[2]], "kind": ["split"], "value": [2.0]},
        schema={"symbol": pl.Utf8, "ex_date": pl.Date, "kind": pl.Utf8, "value": pl.Float64},
    )
    mem = pl.DataFrame(
        {"symbol": ["A", "B"], "start": [D[0], D[1]], "end": [None, None]},
        schema={"symbol": pl.Utf8, "start": pl.Date, "end": pl.Date},
    )
    return Dataset(prices, actions, mem, {"membership_point_in_time": True})


def test_validate_flags_bad_rows_without_dropping():
    ds = _ds()
    bad = ds.prices.with_columns(
        pl.when((pl.col("symbol") == "A") & (pl.col("date") == D[1]))
        .then(5.0)
        .otherwise(pl.col("high"))
        .alias("high")
    )
    issues = validate(bad)
    assert any(i.problem == "high below open/close" and i.symbol == "A" for i in issues)
    assert any("moved" in i.problem and i.symbol == "B" for i in issues)
    assert bad.height == 6


def test_save_load_roundtrip(tmp_path):
    ds = _ds()
    save(ds, tmp_path)
    back = load(tmp_path)
    assert back.prices.equals(ds.prices)
    assert back.point_in_time_membership


def test_to_panel():
    p = to_panel(_ds())
    assert p.symbols == ["A", "B"] and p.T == 3
    assert p.fields["close"][2, 1] == 10.5
    assert p.member[:, 1].tolist() == [False, True, True]
    assert len(p.actions) == 1 and p.actions[0].ex_bar == 2 and p.actions[0].ratio == 2.0


def test_download_with_fake_yahoo(monkeypatch, tmp_path):
    import sys
    import types

    import pandas as pd

    idx = pd.to_datetime(["2024-01-01", "2024-01-02", "2024-01-03"]).tz_localize("Asia/Kolkata")
    frame = pd.DataFrame(
        {
            "Open": [50.0, 51, 52],
            "High": [51.0, 52, 53],
            "Low": [49.0, 50, 51],
            "Close": [50.5, 51.5, 52.5],
            "Adj Close": [50.0, 51, 52],
            "Volume": [2000, 2000, 1000],
            "Dividends": [0.0, 0.0, 1.0],
            "Stock Splits": [0.0, 0.0, 2.0],
        },
        index=idx,
    )

    class Ticker:
        def __init__(self, sym):
            self.sym = sym

        def history(self, **kw):
            assert kw["auto_adjust"] is False and kw["actions"] is True
            return frame if self.sym == "AAA.NS" else frame.iloc[0:0]

    monkeypatch.setitem(sys.modules, "yfinance", types.SimpleNamespace(Ticker=Ticker))
    from nick.data.nifty import download

    ds = download(["AAA", "ZZZ"], date(2024, 1, 1), progress=False)
    assert ds.prices["close"].to_list() == [101.0, 103.0, 52.5]
    assert ds.prices["volume"].to_list() == [1000.0, 1000.0, 1000.0]
    assert set(ds.actions["kind"].to_list()) == {"split", "dividend"}
    assert ds.meta["failed"] == ["ZZZ: no data"]
    assert not ds.point_in_time_membership
    save(ds, tmp_path)
    p = to_panel(load(tmp_path))
    assert p.actions and p.actions[0].ex_bar == 2

    changes = pl.DataFrame({"date": [date(2024, 1, 2)], "added": ["ZZZ"], "removed": ["OLD"]})
    seen = []
    real = Ticker.history

    def history(self, **kw):
        seen.append(self.sym)
        return real(self, **kw)

    monkeypatch.setattr(Ticker, "history", history)
    ds = download(["AAA", "ZZZ"], date(2024, 1, 1), changes=changes, progress=False)
    assert sorted(seen) == ["AAA.NS", "OLD.NS", "ZZZ.NS"]
    assert ds.point_in_time_membership
    assert "OLD: no data" in ds.meta["failed"]


def test_builtin_membership_has_50_members_every_day():
    from nick.data.nifty import read_membership

    m = read_membership()
    changes = set(m["start"].to_list()) | set(m["end"].drop_nulls().to_list())
    for d in [
        *(x for x in changes if x > date(2008, 1, 31)),
        date(2013, 6, 3),
        date(2020, 3, 20),
        date(2023, 7, 3),
        date(2025, 8, 1),
        date(2025, 9, 30),
        date(2026, 9, 29),
        date(2026, 10, 1),
    ]:
        live = m.filter((pl.col("start") <= d) & (pl.col("end").is_null() | (pl.col("end") > d)))
        assert live.height == 50, d
    hdfc = m.filter(pl.col("symbol") == "HDFC").row(0, named=True)
    assert hdfc["end"] == date(2023, 7, 13)
    assert m.filter(pl.col("symbol") == "LTM")["start"].to_list() == [date(2023, 7, 13)]


def test_builtin_membership_has_nses_dates():
    from nick.data.nifty import read_membership

    m = read_membership()

    def joined(symbol):
        return m.filter(pl.col("symbol") == symbol)["start"].to_list()

    assert joined("NESTLEIND") == [date(2019, 9, 27)]  # announced on 28 August
    assert joined("KOTAKBANK") == [date(2010, 4, 8)]
    assert joined("COALINDIA") == [date(2011, 10, 10)]
    assert joined("ASIANPAINT") == [date(2012, 4, 27)]


def test_clip_and_compare_membership():
    from nick.data.nifty import clip_membership, compare_with_today

    m = pl.DataFrame(
        {
            "symbol": ["A", "B", "C"],
            "start": [date(2010, 1, 1), date(2010, 1, 1), date(2016, 1, 1)],
            "end": [date(2012, 1, 1), None, None],
        }
    )
    c = clip_membership(m, date(2015, 1, 1))
    assert c["symbol"].to_list() == ["B", "C"]
    assert c["start"].to_list() == [date(2015, 1, 1), date(2016, 1, 1)]
    assert compare_with_today(m, ["B", "D"]) == (["D"], ["C"])
