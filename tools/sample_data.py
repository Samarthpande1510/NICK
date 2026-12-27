"""Makes the practice prices that come with NICK. Every stock and every price is made up.

python tools/sample_data.py
"""

import json
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import polars as pl

OUT = Path(__file__).resolve().parents[1] / "src/nick/data/sample"
FIRST, LAST = date(2015, 1, 1), date(2024, 12, 31)
HOLIDAYS = {(1, 26), (5, 1), (8, 15), (10, 2), (12, 25)}
SEED = 16  # the docs' first strategy earns less than holding everything, as most do
IN_INDEX = 30

SECTORS = {
    "bank": ["MANGOBANK", "TIGERBANK", "OWLFINANCE", "PIGGYBANK", "HILLBANK", "RAINYDAY"],
    "tech": ["CLOUDCHAI", "BYTEBAZAAR", "PIXELPEACOCK", "ROBOCOBRA", "MOONCODE"],
    "food": ["MONSOONTEA", "CHILLICHIPS", "SWANDAIRY", "GOLDENGHEE", "COCONUTCO", "LEMONSODA"],
    "energy": ["SUNFARM", "WINDYHILL", "RIVERPOWER", "STARFUEL"],
    "health": ["NEEMPHARMA", "LOTUSCARE", "TULSILABS", "HAPPYTOOTH"],
    "cars": ["AUTORICKSHAW", "TURTLEMOTORS", "FALCONBIKES", "ELEPHANTTYRE"],
    "build": ["BRICKBYBRICK", "TALLTOWERS", "STONEELEPHANT", "IRONLOTUS"],
    "fun": ["KITEFLIX", "CRICKETCLUB", "DREAMYCAT"],
}


def trading_days() -> list[date]:
    days = [FIRST + timedelta(days=i) for i in range((LAST - FIRST).days + 1)]
    return [d for d in days if d.weekday() < 5 and (d.month, d.day) not in HOLIDAYS]


def tick(x: np.ndarray) -> np.ndarray:
    return np.round(np.round(x * 20) / 20, 2)


def wobble(rng: np.random.Generator, T: int, size: float, stay: float) -> np.ndarray:
    """Calm and stormy times: a volatility that drifts around 1."""
    x = np.zeros(T)
    for t in range(1, T):
        x[t] = stay * x[t - 1] + rng.normal(0, size)
    return np.exp(x - x.var() / 2)


def main() -> None:
    rng = np.random.default_rng(SEED)
    days = trading_days()
    T = len(days)
    symbols = sorted(s for names in SECTORS.values() for s in names)
    sector = {s: k for k, names in SECTORS.items() for s in names}

    def shocks(size: float) -> np.ndarray:
        z = rng.standard_t(5, T) / np.sqrt(5 / 3)
        return size * wobble(rng, T, 0.06, 0.985) * z

    market = shocks(0.0085) + 0.0006
    group = {k: shocks(0.0060) for k in SECTORS}
    prices, actions = [], []
    size = {}
    for s in symbols:
        beta, own = rng.uniform(0.6, 1.4), rng.uniform(0.009, 0.016)
        r = beta * market + group[sector[s]] + shocks(own) + rng.normal(0, 0.00025)
        r = np.clip(r, -0.18, 0.18)
        night = 0.35 * r + rng.normal(0, 0.003, T)
        start = float(np.exp(rng.uniform(np.log(80), np.log(900))))
        value = start * np.exp(np.cumsum(r))
        before = np.concatenate([[start], value[:-1]])
        opened = before * np.exp(night)
        spread = np.abs(r) * 0.25 + own * 0.6
        high = np.maximum(opened, value) * np.exp(spread * rng.exponential(0.8, T))
        low = np.minimum(opened, value) * np.exp(-spread * rng.exponential(0.8, T))

        shares = np.ones(T)
        high_price = np.flatnonzero(value[: T - 100] > 2000)
        if len(high_price):
            on = int(high_price[0]) + int(rng.integers(20, 60))
            shares[on:] = rng.choice([2, 5])
            actions.append((s, days[on], "split", float(shares[on])))

        paid = np.zeros(T)
        if rng.random() < 0.8:
            rate = rng.uniform(0.004, 0.022)
            month, day = int(rng.integers(5, 10)), int(rng.integers(3, 27))
            for year in range(FIRST.year, LAST.year + 1):
                on = next(i for i, d in enumerate(days) if d >= date(year, month, day))
                cash = max(round(value[on - 1] / shares[on - 1] * rate * 2) / 2, 0.5)
                if shares[on] == shares[on - 1]:
                    paid[on] = cash
                    actions.append((s, days[on], "dividend", cash))
        left = np.cumprod(1 - paid / (before / shares))
        k = left / shares
        o, h, lo, c = (tick(x * k) for x in (opened, high, low, value))
        h, lo = np.maximum.reduce([o, h, c]), np.minimum.reduce([o, lo, c])
        turnover = rng.uniform(3e8, 3e9) * np.exp(rng.normal(0, 0.35, T)) * (1 + 25 * np.abs(r))
        vol = turnover / c
        zeros = 10 ** (np.floor(np.log10(vol)) - 2)
        vol = np.round(vol / zeros) * zeros
        size[s] = value * rng.uniform(0.5, 2) / start
        prices.append(
            pl.DataFrame(
                {
                    "date": days,
                    "symbol": s,
                    "open": o,
                    "high": h,
                    "low": lo,
                    "close": c,
                    "volume": vol,
                }
            )
        )

    # the 30 biggest companies, checked once a year
    members: list[dict[str, object]] = []
    now: dict[str, date] = {}
    for year in range(FIRST.year, LAST.year + 1):
        on = next(i for i, d in enumerate(days) if d >= date(year, 1 if year == 2015 else 4, 1))
        top = set(sorted(symbols, key=lambda s: -size[s][max(on - 1, 0)])[:IN_INDEX])
        for s in sorted(set(now) - top):
            members.append({"symbol": s, "start": now.pop(s), "end": days[on]})
        for s in top - set(now):
            now[s] = days[on]
    members += [{"symbol": s, "start": d, "end": None} for s, d in now.items()]

    OUT.mkdir(parents=True, exist_ok=True)
    px = pl.concat(prices).sort("symbol", "date")
    px.write_parquet(OUT / "prices.parquet", compression="zstd", compression_level=22)
    pl.DataFrame(
        sorted(actions),
        schema={"symbol": pl.Utf8, "ex_date": pl.Date, "kind": pl.Utf8, "value": pl.Float64},
        orient="row",
    ).write_parquet(OUT / "actions.parquet")
    pl.DataFrame(members, schema={"symbol": pl.Utf8, "start": pl.Date, "end": pl.Date}).sort(
        "symbol", "start"
    ).write_parquet(OUT / "membership.parquet")
    meta = {
        "source": "made up by tools/sample_data.py, not real companies or prices",
        "sample": True,
        "membership_point_in_time": True,
        "membership_until": LAST.isoformat(),
    }
    (OUT / "meta.json").write_text(json.dumps(meta, indent=2) + "\n")


if __name__ == "__main__":
    main()
