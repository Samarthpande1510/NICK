"""Works out splits, bonuses, demergers, rights issues and dividends for NSE's raw prices."""

from __future__ import annotations

import math
from bisect import bisect_left
from collections import defaultdict
from datetime import date
from statistics import mean, median

import polars as pl

from nick.data.adjust import CorporateAction

NEAR = 5
WINDOW = 10
SHARE_KINDS = ("split", "bonus")
VALUE_KINDS = ("demerger", "rights")


class Bars:
    def __init__(self, p: pl.DataFrame) -> None:
        p = p.sort("date")
        self.dates: list[date] = p["date"].to_list()
        self.open: list[float] = p["open"].to_list()
        self.close: list[float] = p["close"].to_list()

    def on(self, d: date) -> int | None:
        """The first bar on or after the day, if there is one before it to compare with."""
        i = bisect_left(self.dates, d)
        return i if 0 < i < len(self.dates) else None

    def gap(self, i: int) -> float:
        return self.close[i - 1] / self.open[i]


def _far(a: float, b: float) -> float:
    return abs(math.log(a / b))


def _off_grid(values: list[float]) -> float:
    return mean(abs(v * 20 - round(v * 20)) for v in values)


def _splits(
    sym: str, bars: Bars, yahoo: dict[date, float], listed: dict[date, float]
) -> tuple[dict[int, float], dict[int, float], list[str]]:
    """The split on each bar, and how much of it Yahoo doesn't list."""
    at: dict[int, list[float]] = defaultdict(lambda: [1.0, 1.0])
    for k, src in enumerate((yahoo, listed)):
        for d, r in src.items():
            i = bars.on(d)
            if i is not None:
                at[i][k] *= r
    splits: dict[int, float] = {}
    unlisted: dict[int, float] = {}
    problems = []
    for i, (y, e) in sorted(at.items()):
        best = min((1.0, y, e, y * e), key=lambda r: _far(bars.gap(i), r))
        where = i
        if best == 1 and y != 1:
            around = range(max(1, i - NEAR), min(len(bars.dates), i + NEAR + 1))
            where = min(around, key=lambda j: _far(bars.gap(j), y))
            if _far(bars.gap(where), y) < _far(bars.gap(where), 1):
                best = y
        if best == 1:
            problems.append(
                f"{sym} {bars.dates[i]}: a listed split of {y * e:g} isn't in the price"
            )
        else:
            splits[where] = splits.get(where, 1.0) * best
        if best != y:
            unlisted[where] = best / y
    return splits, unlisted, problems


def _values(
    sym: str, bars: Bars, events: list[dict[str, object]]
) -> tuple[dict[int, tuple[str, float]], list[str]]:
    """What one old share got from a demerger or a rights issue."""
    out: dict[int, tuple[str, float]] = {}
    problems = []
    for e in events:
        d, kind, ratio, cash = e["date"], str(e["kind"]), e["ratio"], e["cash"]
        assert isinstance(d, date)
        i = bars.on(d)
        if i is None:
            continue
        before = bars.close[i - 1]
        if kind == "rights":
            assert isinstance(ratio, float) and isinstance(cash, float)
            v = (before - cash) * ratio / (1 + ratio)
        else:
            v = cash if isinstance(cash, float) else before - bars.open[i]
        if 0 < v < before:
            out[i] = (kind, v)
        else:
            problems.append(f"{sym} {d}: the price didn't fall after the {kind}")
    return out, problems


def _dividends(
    paid: list[tuple[date, float]], unlisted: list[tuple[date, float]]
) -> list[tuple[date, float]]:
    """Undo what Yahoo took off old dividends for bonuses and rights issues it doesn't list.

    Companies pay round amounts, so the change is dropped if it makes them less round.
    """
    paid = sorted(paid)
    steps = sorted(unlisted)
    for n, (d, f) in reversed(list(enumerate(steps))):
        since = steps[n - 1][0] if n else date.min
        some = [v for x, v in paid if since < x <= d]
        if not some or _off_grid([v * f for v in some]) < _off_grid(some) + 0.001:
            paid = [(x, v * f if x <= d else v) for x, v in paid]
    return paid


def _missing(sym: str, bars: Bars, yahoo: pl.DataFrame, known: set[int]) -> list[str]:
    """Days where Yahoo changed the size of older prices and we don't know why."""
    theirs = dict(zip(yahoo["date"].to_list(), yahoo["close"].to_list(), strict=True))
    both = [i for i, d in enumerate(bars.dates) if theirs.get(d)]
    k = [bars.close[i] / theirs[bars.dates[i]] for i in both]
    out = []
    for n in range(1, len(both)):
        if _far(k[n - 1], k[n]) < 0.02:
            continue
        step = median(k[max(0, n - WINDOW) : n]) / median(k[n : n + WINDOW])
        i = both[n]
        if i in known or _far(step, k[n - 1] / k[n]) > 0.005 or step < 1.02:
            continue
        if _far(bars.gap(i), step) < _far(bars.gap(i), 1):
            out.append(
                f"{sym} {bars.dates[i]}: price fell by a factor of {step:.3f}, cause unknown"
            )
    return out


def work_out(
    prices: pl.DataFrame, yahoo: pl.DataFrame, actions: pl.DataFrame, events: pl.DataFrame
) -> tuple[list[CorporateAction], list[str]]:
    out: list[CorporateAction] = []
    problems: list[str] = []
    for sym in prices["symbol"].unique().sort().to_list():
        bars = Bars(prices.filter(pl.col("symbol") == sym))
        acts = actions.filter(pl.col("symbol") == sym)
        ev = events.filter(pl.col("symbol") == sym)
        listed: dict[date, float] = {}
        for e in ev.filter(pl.col("kind").is_in(SHARE_KINDS)).iter_rows(named=True):
            listed[e["date"]] = listed.get(e["date"], 1.0) * e["ratio"]
        by_yahoo = dict(acts.filter(pl.col("kind") == "split").select("ex_date", "value").rows())
        splits, unlisted, p1 = _splits(sym, bars, by_yahoo, listed)
        values, p2 = _values(sym, bars, ev.filter(pl.col("kind").is_in(VALUE_KINDS)).to_dicts())
        steps = [(bars.dates[i], f) for i, f in unlisted.items()]
        steps += [
            (bars.dates[i], bars.close[i - 1] / (bars.close[i - 1] - v))
            for i, (kind, v) in values.items()
            if kind == "rights"
        ]
        paid = acts.filter(pl.col("kind") == "dividend").select("ex_date", "value").rows()
        out += [CorporateAction(sym, bars.dates[i], "split", r) for i, r in splits.items()]
        out += [CorporateAction(sym, bars.dates[i], kind, v) for i, (kind, v) in values.items()]
        divs = dict(_dividends(paid, steps))
        fixed = ev.filter(pl.col("kind") == "dividend").select("date", "cash").rows()
        divs.update((d, v) for d, v in fixed if bars.on(d) is not None)
        out += [CorporateAction(sym, d, "dividend", v) for d, v in divs.items() if v]
        theirs = yahoo.filter(pl.col("symbol") == sym)
        problems += p1 + p2 + _missing(sym, bars, theirs, set(splits) | set(values))
    return sorted(out, key=lambda a: (a.symbol, a.ex_date, a.kind)), problems
