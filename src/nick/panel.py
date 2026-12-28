"""Date x symbol market data with the dated side tables."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date

import numpy as np
from numpy.typing import NDArray

from nick.avail import Phase

FloatArr = NDArray[np.float64]
BoolArr = NDArray[np.bool_]

# the `symbol` of a filing that is about every stock, like inflation
EVERY_STOCK = -1

_VALUE_COLS = (
    "eps",
    "revenue",
    "book_value",
    "net_income",
    "score",
    "e_score",
    "s_score",
    "g_score",
)

PRICE_FIELDS = ("open", "high", "low", "close", "volume", "vwap")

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
    symbol: int
    period: int
    pub_bar: int
    values: dict[str, float]
    period_end_bar: int = -1


@dataclass(frozen=True)
class Action:
    symbol: int
    ex_bar: int
    ratio: float
    split: float | None = None


@dataclass(frozen=True)
class Ending:
    """A stock that stopped trading. `cash` is paid per share, on top of any new shares."""

    symbol: int
    bar: int
    into: int | None = None
    ratio: float = 1.0
    cash: float | None = None


@dataclass
class Panel:
    dates: list[date]
    symbols: list[str]
    fields: dict[str, FloatArr]
    member: BoolArr
    filings: dict[str, list[Filing]] = field(default_factory=dict)
    actions: list[Action] = field(default_factory=list)
    endings: list[Ending] = field(default_factory=list)

    @property
    def T(self) -> int:
        return len(self.dates)

    @property
    def S(self) -> int:
        return len(self.symbols)

    @property
    def days_a_year(self) -> int:
        """252, or 365 for markets that never close, like crypto."""
        weekend = sum(d.weekday() >= 5 for d in self.dates)
        return 365 if weekend > 0.2 * self.T else 252

    def copy(self) -> Panel:
        return replace(
            self,
            fields={k: v.copy() for k, v in self.fields.items()},
            member=self.member.copy(),
            filings={k: list(v) for k, v in self.filings.items()},
            actions=list(self.actions),
        )

    def week_id(self) -> NDArray[np.int64]:
        return np.array([week_id(d) for d in self.dates], dtype=np.int64)

    def month_id(self) -> NDArray[np.int64]:
        return np.array([month_id(d) for d in self.dates], dtype=np.int64)


def week_id(d: date) -> int:
    year, week, _ = d.isocalendar()
    return year * 100 + week


def month_id(d: date) -> int:
    return d.year * 100 + d.month


def random_panel(
    rng: np.random.Generator,
    T: int = 60,
    S: int = 4,
    start: date = date(2024, 1, 1),
    with_filings: bool = True,
    with_actions: bool = True,
    gaps: float = 0.03,
    weekends: bool = False,
) -> Panel:
    import datetime as dt

    dates: list[date] = []
    d = start
    while len(dates) < T:
        if weekends or d.weekday() < 5:
            dates.append(d)
        d += dt.timedelta(days=1)
    rets = rng.normal(0, 0.02, size=(T, S))
    close = 100 * np.exp(np.cumsum(rets, axis=0))
    open_ = close * np.exp(rng.normal(0, 0.005, size=(T, S)))
    high = np.maximum(open_, close) * (1 + np.abs(rng.normal(0, 0.005, size=(T, S))))
    low = np.minimum(open_, close) * (1 - np.abs(rng.normal(0, 0.005, size=(T, S))))
    vol = rng.integers(1_000, 100_000, size=(T, S)).astype(np.float64)
    vwap = (high + low + close) / 3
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
                    re_pub = pub + int(rng.integers(1, 20))
                    if re_pub < T:
                        rows.append(
                            Filing(
                                s, q, re_pub, {k: float(rng.normal(5, 1)) for k in _VALUE_COLS}, end
                            )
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
                actions.append(
                    Action(s, int(rng.integers(1, T)), float(rng.choice([2.0, 5.0, 1.02])))
                )
    if with_filings:
        filings |= _random_economy_and_deals(rng, T, S)
    return Panel(
        dates,
        [f"S{i}" for i in range(S)],
        {"open": open_, "high": high, "low": low, "close": close, "volume": vol, "vwap": vwap},
        member,
        filings,
        actions,
    )


def _random_economy_and_deals(rng: np.random.Generator, T: int, S: int) -> dict[str, list[Filing]]:
    names = ("inflation", "gdp_growth", "unemployment", "industrial_production")
    economy: list[Filing] = []
    for q in range(T // 10 + 1):
        pub = q * 10 + int(rng.integers(1, 8))
        # first release, then two revisions
        for bar in (pub, pub + 10, pub + 20):
            if bar < T:
                row = {k: float(rng.normal(5, 1)) for k in names}
                economy.append(Filing(EVERY_STOCK, q, bar, row, q * 10))
    deals: list[Filing] = []
    for s in range(S):
        for n, bar in enumerate(sorted(rng.integers(0, T, size=T // 12 + 1).tolist())):
            pub = bar + int(rng.integers(1, 4))
            if pub < T:
                shares = float(rng.normal(0, 1000))
                deals.append(Filing(s, n, pub, {"shares": shares, "value": shares * 100}, bar))
    return {"economy": economy, "economy_latest": economy, "insider_trades": deals}
