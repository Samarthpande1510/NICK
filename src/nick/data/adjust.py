"""Point-in-time price adjustment (Tu, Xiang and Huang 2026 show back-adjustment leaks)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date

import numpy as np
from numpy.typing import NDArray


@dataclass(frozen=True)
class CorporateAction:
    symbol: str
    ex_date: date
    kind: str
    value: float

    def ratio(self, prev_close: float) -> float:
        if self.kind == "split":
            return self.value
        if prev_close <= self.value or math.isnan(prev_close):
            return 1.0
        return prev_close / (prev_close - self.value)


def unadjust_splits(
    prices: NDArray[np.float64], dates: list[date], splits: list[tuple[date, float]]
) -> NDArray[np.float64]:
    out = prices.astype(np.float64).copy()
    for ex, r in splits:
        before = np.array([d < ex for d in dates])
        out[before] *= r
    return out


def cumulative_factor(
    raw_close: NDArray[np.float64],
    dates: list[date],
    actions: list[CorporateAction],
    total_return: bool = True,
) -> NDArray[np.float64]:
    c = np.ones(len(dates))
    idx = {d: i for i, d in enumerate(dates)}
    for a in sorted(actions, key=lambda a: a.ex_date):
        if a.kind != "split" and not total_return:
            continue
        i = idx.get(a.ex_date)
        if i is None:
            later = [j for j, d in enumerate(dates) if d > a.ex_date]
            if not later:
                continue
            i = later[0]
        seen = raw_close[:i][~np.isnan(raw_close[:i])]
        prev = float(seen[-1]) if len(seen) else math.nan
        c[i:] *= a.ratio(prev)
    return c


def pit_window(
    raw: NDArray[np.float64], factor: NDArray[np.float64], t: int, n: int
) -> NDArray[np.float64]:
    lo = t - n + 1
    if lo < 0:
        raise IndexError("window starts before the data")
    return raw[lo : t + 1] * factor[lo : t + 1] / factor[t]


def back_adjusted(raw: NDArray[np.float64], factor: NDArray[np.float64]) -> NDArray[np.float64]:
    return raw * factor / factor[-1]
