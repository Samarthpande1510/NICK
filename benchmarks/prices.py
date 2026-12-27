"""Made-up daily prices from a fixed seed."""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np

from nick.panel import Panel


def weekdays(n: int, start: date = date(2010, 1, 4)) -> list[date]:
    out = []
    d = start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def made_up(days: int, stocks: int, seed: int = 42) -> Panel:
    rng = np.random.default_rng(seed)
    shape = (days, stocks)
    vol = rng.uniform(0.01, 0.03, stocks)
    start = rng.uniform(50, 2000, stocks)
    market = rng.normal(0.0003, 0.008, (days, 1))
    close = start * np.exp(np.cumsum(market + rng.normal(0, 1, shape) * vol, axis=0))
    open_ = np.vstack([start, close[:-1]]) * np.exp(rng.normal(0, 0.3, shape) * vol)
    high = np.maximum(open_, close) * (1 + np.abs(rng.normal(0, 0.3, shape)) * vol)
    low = np.minimum(open_, close) * (1 - np.abs(rng.normal(0, 0.3, shape)) * vol)
    fields = {
        "open": open_.round(2),
        "high": high.round(2),
        "low": low.round(2),
        "close": close.round(2),
        "volume": rng.integers(100_000, 5_000_000, shape).astype(float),
    }
    fields["vwap"] = (fields["high"] + fields["low"] + fields["close"]) / 3
    names = [f"S{i:03d}" for i in range(stocks)]
    return Panel(weekdays(days), names, fields, np.ones(shape, dtype=bool))
