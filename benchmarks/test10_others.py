"""The 6 mistakes of test 10 in vectorbt and in the rerun check. Needs vectorbt."""

from __future__ import annotations

import csv
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE / "outside")]

import numpy as np
import pandas as pd
from cases import Market, Signals, eps, out, random_market, ret
from test2_others import in_vectorbt, listen, rerun


def slope(y: pd.DataFrame, x: pd.DataFrame) -> pd.Series:
    """One number for each stock, from every row there is."""
    ok = x.notna() & y.notna()
    x, y = x.where(ok), y.where(ok)
    return ((x - x.mean()) * (y - y.mean())).sum() / ((x - x.mean()) ** 2).sum()


def slope_so_far(y: pd.DataFrame, x: pd.DataFrame, n: int | None = None) -> pd.DataFrame:
    def mean(v: pd.DataFrame) -> pd.DataFrame:
        return v.expanding(20).mean() if n is None else v.rolling(n).mean()

    ok = x.notna() & y.notna()
    x, y = x.where(ok), y.where(ok)
    return (mean(x * y) - mean(x) * mean(y)) / (mean(x * x) - mean(x) ** 2)


def model(d: Market, all_years: bool) -> Signals:
    r = ret(d)
    b = slope(r, r.shift(1)) if all_years else slope_so_far(r, r.shift(1))
    return Signals(r * b > 0, out(d))


def pair(d: Market, all_years: bool) -> Signals:
    other = pd.DataFrame({c: d.close.iloc[:, 0] for c in d.close})
    b = slope(d.close, other) if all_years else slope_so_far(d.close, other, 20)
    gap = d.close - other * b
    return Signals((gap - gap.rolling(5).mean()) / gap.rolling(5).std() < -1, out(d))


def smooth(d: Market, two_sided: bool) -> Signals:
    line = d.close.ewm(span=5, adjust=False).mean()
    if two_sided:
        line = line[::-1].ewm(span=5, adjust=False).mean()[::-1]
    return Signals((d.close > line) & (d.close.shift(1) <= line.shift(1)), out(d))


def limit(d: Market, at_the_high: bool) -> Signals:
    if at_the_high:
        return Signals(d.open > d.close.shift(1), out(d), lag=0, price="high", short=True)
    # known before the open: yesterday's high, filled only on days that reach it
    d.fill = np.maximum(d.open, d.high.shift(1))
    reached = (d.open.shift(1) > d.close.shift(2)) & (d.high >= d.high.shift(1))
    return Signals(reached, out(d), lag=0, price="fill", short=True)


def economy(d: Market, column: str) -> Signals:
    one = eps(d, "report_date", column).iloc[:, 0]
    return Signals(pd.DataFrame({c: one < 5 for c in d.close}), out(d))


def deals(d: Market, day: str) -> Signals:
    return Signals(eps(d, day, "eps") > 5, out(d))


SIX = {
    "model fitted on the test years": ("whole history", model, True, False),
    "pair ratio from the whole period": ("whole history", pair, True, False),
    "two-sided smoothing filters": ("whole history", smooth, True, False),
    "recalculating after a fill": ("same bar", limit, True, False),
    "revised economic figures": ("data as of today", economy, "eps_latest", "eps"),
    "director dealings on the trade date": (
        "publication date",
        deals,
        "period_end",
        "report_date",
    ),
}


def main() -> None:
    d = random_market()
    in_vectorbt(d, smooth(d, False))
    rows = []
    for name, (kind, rule, leaky, fixed) in SIX.items():
        a = listen(lambda r=rule, x=leaky: in_vectorbt(d, r(d, x)))
        b = listen(lambda r=rule, x=fixed: in_vectorbt(d, r(d, x)))
        again = [rerun(d, lambda m, r=rule, x=x: r(m, x)) for x in (leaky, fixed)]
        rows.append((name, kind, *a, b[0], *again))
        print(*rows[-1], b[1], sep=" | ")
    head = "name,kind,vectorbt_leaky,vectorbt_said,vectorbt_fixed,rerun_leaky,rerun_fixed"
    with open(HERE / "results/test10_others.csv", "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(head.split(","))
        w.writerows(rows)


if __name__ == "__main__":
    main()
