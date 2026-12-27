"""Test 2: what other tools say about the leaky examples. Needs vectorbt and backtrader."""

from __future__ import annotations

import csv
import io
import logging
import sys
import warnings
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE / "outside")]

import backtrader as bt
import numpy as np
import pandas as pd
import vectorbt as vbt
from cases import CASES, Market, Signals, random_market


def listen(run) -> tuple[str, str]:
    """What the user sees: stopped, warned, or nothing."""
    text = io.StringIO()
    log = logging.StreamHandler(text)
    logging.getLogger().addHandler(log)
    try:
        with (
            warnings.catch_warnings(record=True) as seen,
            redirect_stdout(text),
            redirect_stderr(text),
        ):
            warnings.simplefilter("always")
            result = run()
    except Exception as e:  # noqa: BLE001
        return "stopped", f"{type(e).__name__}: {e}"
    finally:
        logging.getLogger().removeHandler(log)
    said = " / ".join({str(w.message).splitlines()[0] for w in seen}) + text.getvalue()
    return ("said something" if said else "ran without a word"), said or f"{result} trades"


def in_vectorbt(d: Market, s: Signals) -> int:
    def late(x: pd.DataFrame, n: int) -> pd.DataFrame:
        return x.shift(n, fill_value=False)

    price = getattr(d, s.price).copy()
    out = late(s.exit, s.exit_lag)
    entry = late(s.entry, s.lag)
    if s.exit_price != s.price:
        price = price.where(~out, getattr(d, s.exit_price))
    kw: dict = {"price": price, "freq": "1D"}
    if s.size is not None:
        kw["size"] = s.size.shift(s.lag) * 100_000 / price
    if s.short:
        pf = vbt.Portfolio.from_signals(d.close, short_entries=entry, short_exits=out, **kw)
    else:
        pf = vbt.Portfolio.from_signals(d.close, entry, out, **kw)
    return int(pf.trades.count().sum())


def rerun(d: Market, rule) -> str:
    """Run again on data that stops earlier. Did any old signal change?"""
    full = rule(d)
    for n in range(15, len(d.close), 11):
        part = rule(d.cut(n))
        for f in ("entry", "exit", "size"):
            a, b = getattr(full, f), getattr(part, f)
            if a is None:
                continue
            a = a.iloc[:n].to_numpy(float)
            if not np.allclose(a, b.to_numpy(float), rtol=1e-9, atol=1e-9, equal_nan=True):
                return "caught"
    return "missed"


class Feed(bt.feeds.PandasData):
    lines = ("extra",)
    params = (("extra", "extra"),)


class Rule(bt.Strategy):
    params = (("want", None), ("size", None))

    def next(self):
        if self.position:
            if len(self) - self.since >= 5:
                self.close()
        elif self.p.want(self):
            self.buy(size=self.p.size(self) if self.p.size else 10)
            self.since = len(self)


# One for each kind of mistake, the way a Backtrader user would write it: with its own lines where
# that works, and otherwise with a column prepared in pandas. `close` means cheat-on-close is on.
KINDS = {
    "future bar": (None, lambda s: s.data.close[1] > s.data.close[0], None, False),
    "future bar, with a check for the last day": (
        None,
        lambda s: len(s) < s.data.buflen() and s.data.close[1] > s.data.close[0],
        None,
        False,
    ),
    "same bar": (None, lambda s: s.data.close[0] > s.data.close[-1], None, True),
    "centered window": (
        lambda d, s: d.close[s].rolling(21, center=True).mean(),
        lambda s: s.data.close[0] > s.data.extra[0],
        None,
        False,
    ),
    "whole history": (
        lambda d, s: (d.close[s] - d.close[s].mean()) / d.close[s].std(),
        lambda s: s.data.extra[0] < -1,
        None,
        False,
    ),
    "position size": (
        None,
        lambda s: s.data.close[0] > s.data.close[-1],
        lambda s: int(5000 / max(s.data.close.array)),
        False,
    ),
    "back-fill": (
        lambda d, s: (d.high[s] - d.low[s]).rolling(20).mean().bfill(),
        lambda s: s.data.close[0] > s.data.close[-1] + 0.2 * s.data.extra[0],
        None,
        False,
    ),
    "data as of today": (
        lambda d, s: d.adj_close[s],
        lambda s: s.data.extra[0] > 60,
        None,
        False,
    ),
    "unfinished period": (
        lambda d, s: d.close[s].groupby(d.close.index.to_period("W")).transform("last"),
        lambda s: s.data.close[0] < s.data.extra[0],
        None,
        False,
    ),
    "publication date": (
        lambda d, s: (
            d.filings[d.filings.symbol == s]
            .set_index("period_end")["eps"]
            .reindex(d.close.index)
            .ffill()
        ),
        lambda s: s.data.extra[0] > 5,
        None,
        False,
    ),
}


def in_backtrader(d: Market, kind: str) -> int:
    column, want, size, cheat = KINDS[kind]
    total = 0
    for s in d.close.columns[:3]:
        df = pd.DataFrame({f: getattr(d, f)[s] for f in ("open", "high", "low", "close", "volume")})
        df["extra"] = 0.0 if column is None else column(d, s)
        cerebro = bt.Cerebro(stdstats=False)
        cerebro.adddata(Feed(dataname=df))
        cerebro.addstrategy(Rule, want=want, size=size)
        cerebro.broker.set_coc(cheat)
        cerebro.addanalyzer(bt.analyzers.TradeAnalyzer, _name="t")
        total += cerebro.run()[0].analyzers.t.get_analysis().total.total
    return total


def main() -> None:
    d = random_market()
    in_vectorbt(d, CASES[0].fixed_py(d))
    rows = []
    for c in CASES:
        seen, said = listen(lambda c=c: in_vectorbt(d, c.leaky_py(d)))
        fixed, _ = listen(lambda c=c: in_vectorbt(d, c.fixed_py(d)))
        rows.append((c.name, c.kind, seen, said, fixed, rerun(d, c.leaky_py), rerun(d, c.fixed_py)))
    other = []
    for kind in KINDS:
        other.append((kind, *listen(lambda k=kind: in_backtrader(d, k))))
    results = HERE / "results"
    with open(results / "test2_vectorbt_and_rerun.csv", "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        head = "name,kind,vectorbt_leaky,vectorbt_said,vectorbt_fixed,rerun_leaky,rerun_fixed"
        w.writerow(head.split(","))
        w.writerows(rows)
    with open(results / "test2_backtrader.csv", "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["kind", "backtrader", "said"])
        w.writerows(other)
    for r in [*rows, *other]:
        print(*r, sep=" | ")


if __name__ == "__main__":
    main()
