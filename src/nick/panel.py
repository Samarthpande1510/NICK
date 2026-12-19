"""In-memory market data: a date x symbol panel plus the dated side tables.

Every datum here has a *knowledge time*: the event at which it became known in
real time. The reference evaluator reads values; the dynamic oracle
(:mod:`nick.oracle`) uses the knowledge times to decide what it may perturb.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date

import numpy as np
from numpy.typing import NDArray

from nick.avail import Phase

FloatArr = NDArray[np.float64]
BoolArr = NDArray[np.bool_]

_VALUE_COLS = ("eps", "revenue", "book_value", "net_income", "score", "e_score", "s_score", "g_score")

PRICE_FIELDS = ("open", "high", "low", "close", "volume", "vwap")

# When each market field becomes known within its bar.
FIELD_PHASE: dict[str, Phase] = {
    "open": Phase.OPEN,
    "high": Phase.CLOSE,
    "low": Phase.CLOSE,
    "close": Phase.CLOSE,
    "volume": Phase.CLOSE,
    "vwap": Phase.CLOSE,
}


@dataclass(frozen=True)
class Filing:
    """One row of an outside dataset, e.g. one quarterly result as published."""

    symbol: int
    period: int  # which period the row describes (e.g. quarter number)
    pub_bar: int  # bar on which it was published (known after that bar's close)
    values: dict[str, float]
    period_end_bar: int = -1  # last bar of the period the row describes (event time)


@dataclass(frozen=True)
class Action:
    """A corporate action: on ``ex_bar`` prices drop by ``ratio`` (2.0 for a 2:1 split)."""

    symbol: int
    ex_bar: int
    ratio: float


@dataclass
class Panel:
    dates: list[date]
    symbols: list[str]
    fields: dict[str, FloatArr]  # each (T, S), raw (unadjusted) prices
    member: BoolArr  # (T, S): point-in-time index membership
    filings: dict[str, list[Filing]] = field(default_factory=dict)
    actions: list[Action] = field(default_factory=list)

    @property
    def T(self) -> int:
        return len(self.dates)

    @property
    def S(self) -> int:
        return len(self.symbols)

    def copy(self) -> Panel:
        return replace(
            self,
            fields={k: v.copy() for k, v in self.fields.items()},
            member=self.member.copy(),
            filings={k: list(v) for k, v in self.filings.items()},
            actions=list(self.actions),
        )

    def week_id(self) -> NDArray[np.int64]:
        return np.array([d.isocalendar()[0] * 100 + d.isocalendar()[1] for d in self.dates], dtype=np.int64)

    def month_id(self) -> NDArray[np.int64]:
        return np.array([d.year * 100 + d.month for d in self.dates], dtype=np.int64)


def random_panel(
    rng: np.random.Generator,
    T: int = 60,
    S: int = 4,
    start: date = date(2024, 1, 1),
    with_filings: bool = True,
    with_actions: bool = True,
    gaps: float = 0.03,
) -> Panel:
    """A small synthetic panel for tests. Business days only; prices are positive."""
    import datetime as dt

    dates: list[date] = []
    d = start
    while len(dates) < T:
        if d.weekday() < 5:
            dates.append(d)
        d += dt.timedelta(days=1)
    rets = rng.normal(0, 0.02, size=(T, S))
    close = 100 * np.exp(np.cumsum(rets, axis=0))
    open_ = close * np.exp(rng.normal(0, 0.005, size=(T, S)))
    high = np.maximum(open_, close) * (1 + np.abs(rng.normal(0, 0.005, size=(T, S))))
    low = np.minimum(open_, close) * (1 - np.abs(rng.normal(0, 0.005, size=(T, S))))
    vol = rng.integers(1_000, 100_000, size=(T, S)).astype(np.float64)
    vwap = (high + low + close) / 3
    # Missing bars (trading halts, bad prints): every field is missing together.
    hole = rng.random((T, S)) < gaps
    for arr in (open_, high, low, close, vol, vwap):
        arr[hole] = np.nan
    member = rng.random((T, S)) > 0.15
    filings: dict[str, list[Filing]] = {}
    if with_filings:
        rows: list[Filing] = []
        for s in range(S):
            for q in range(T // 15 + 1):
                end = q * 15
                pub = end + int(rng.integers(1, 10))
                if pub < T and rng.random() < 0.3:
                    # a restatement of the same period, published later
                    re_pub = pub + int(rng.integers(1, 20))
                    if re_pub < T:
                        rows.append(
                            Filing(s, q, re_pub, {k: float(rng.normal(5, 1)) for k in _VALUE_COLS}, end)
                        )
                if pub < T:
                    rows.append(
                        Filing(
                            s,
                            q,
                            pub,
                            {
                                "eps": float(rng.normal(5, 1)),
                                "revenue": float(rng.normal(100, 10)),
                                "book_value": float(rng.normal(50, 5)),
                                "net_income": float(rng.normal(10, 2)),
                                "score": float(rng.normal(50, 10)),
                                "e_score": float(rng.normal(50, 10)),
                                "s_score": float(rng.normal(50, 10)),
                                "g_score": float(rng.normal(50, 10)),
                            },
                            end,
                        )
                    )
        filings = {"fundamentals": rows, "fundamentals_latest": rows, "esg": rows}
    actions: list[Action] = []
    if with_actions:
        for s in range(S):
            if rng.random() < 0.5:
                actions.append(Action(s, int(rng.integers(1, T)), float(rng.choice([2.0, 5.0, 1.02]))))
    return Panel(
        dates,
        [f"S{i}" for i in range(S)],
        {"open": open_, "high": high, "low": low, "close": close, "volume": vol, "vwap": vwap},
        member,
        filings,
        actions,
    )
