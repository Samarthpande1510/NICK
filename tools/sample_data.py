"""Makes the practice prices that come with NICK. Every stock and every price is made up.

The sizes below were measured on the NIFTY 50 in 2023 and 2024, so the prices move like real ones:
how much, how much together, overnight or during the day, and with how much trading.

python tools/sample_data.py
"""

import json
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import polars as pl

OUT = Path(__file__).resolve().parents[1] / "src/nick/data/sample"
SEED = 9  # picked so that the first strategy in the docs earns less than holding every stock
IN_INDEX = 50

# the days NSE was open
FIRST, LAST = date(2023, 1, 1), date(2024, 12, 31)
CLOSED = """
2023-01-26 2023-03-07 2023-03-30 2023-04-04 2023-04-07 2023-04-14 2023-05-01 2023-06-29
2023-08-15 2023-09-19 2023-10-02 2023-10-24 2023-11-14 2023-11-27 2023-12-25 2024-01-22
2024-01-26 2024-03-08 2024-03-25 2024-03-29 2024-04-11 2024-04-17 2024-05-01 2024-05-20
2024-06-17 2024-07-17 2024-08-15 2024-10-02 2024-11-15 2024-11-20 2024-12-25
"""
WEEKENDS = ["2023-11-12", "2024-01-20", "2024-03-02", "2024-05-18"]
REVIEWS = [date(2023, 3, 31), date(2023, 9, 29), date(2024, 3, 28), date(2024, 9, 30)]

MARKET = 0.0078  # a normal day's move of the whole market
CRASH = -0.045  # one very bad day, like 4 June 2024
SECTOR = 0.0045
STOCK = 0.23  # a normal stock's volatility in a year
MARKET_NIGHT, OWN_NIGHT = 0.27, 0.15  # the part that happens while the market is closed
RESULTS = 0.036  # the extra move when a company reports, 4 times a year
TURNOVER = 3.9e9  # rupees traded in a normal stock on a normal day

SECTORS = {
    "bank": "MANGOBANK TIGERBANK OWLFINANCE PIGGYBANK HILLBANK RAINYDAY PARROTBANK BANYANCREDIT",
    "tech": "CLOUDCHAI BYTEBAZAAR PIXELPEACOCK ROBOCOBRA MOONCODE NIMBUSNINE ROCKETROTI",
    "food": "MONSOONTEA CHILLICHIPS SWANDAIRY GOLDENGHEE COCONUTCO LEMONSODA PAPADPALACE KULFICORNER",
    "energy": "SUNFARM WINDYHILL RIVERPOWER STARFUEL THUNDERGRID GEYSERGAS COALCAMEL",
    "health": "NEEMPHARMA LOTUSCARE TULSILABS HAPPYTOOTH GINGERGENE OWLOPTICS",
    "cars": "AUTORICKSHAW TURTLEMOTORS FALCONBIKES ELEPHANTTYRE CAMELCABS SNAILSCOOTERS",
    "build": "BRICKBYBRICK TALLTOWERS STONEELEPHANT BAMBOOBEAMS CEMENTCRANE MARBLEMONKEY",
    "metal": "IRONLOTUS COPPERCOBRA TINTORTOISE STEELSPARROW SILVERSTORK ZINCZEBRA",
    "fun": "KITEFLIX CRICKETCLUB DREAMYCAT CARROMKING PUPPETPOST YOYOYATRA",
}


def trading_days() -> list[date]:
    days = [FIRST + timedelta(days=i) for i in range((LAST - FIRST).days + 1)]
    return [d for d in days if str(d) in WEEKENDS or (d.weekday() < 5 and str(d) not in CLOSED)]


def tick(x: np.ndarray) -> np.ndarray:
    return np.round(np.round(x * 20) / 20, 2)


def drift(rng: np.random.Generator, T: int, size: float, stay: float) -> np.ndarray:
    """A number that wanders around 0 and is about `size` away from it."""
    x = np.zeros(T)
    x[0] = rng.normal(0, size)
    for t in range(1, T):
        x[t] = stay * x[t - 1] + rng.normal(0, size * np.sqrt(1 - stay**2))
    return x


def moves(
    rng: np.random.Generator, T: int, size: float, night: float, wild: float
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Moves overnight and during the day, and how stormy each day is."""
    storm = np.exp(drift(rng, T, wild, 0.9) - wild**2)
    fat = rng.standard_t(4.5, (2, T)) / np.sqrt(4.5 / 2.5)
    return size * np.sqrt(night) * storm * fat[0], size * np.sqrt(1 - night) * storm * fat[1], storm


def make() -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame]:
    rng = np.random.default_rng(SEED)
    days = trading_days()
    T = len(days)
    sector = {s: k for k, names in SECTORS.items() for s in names.split()}
    symbols = sorted(sector)

    market = moves(rng, T, MARKET, MARKET_NIGHT, 0.4)
    market[1][rng.integers(60, T - 60)] = CRASH
    group = {k: moves(rng, T, SECTOR, 0.2, 0.3) for k in SECTORS}
    prices, actions = [], []
    worth = {}
    first_price = dict(
        zip(
            symbols,
            np.exp(rng.normal(np.log(1300), 0.9, len(symbols))).clip(150, 9000),
            strict=True,
        )
    )
    dear = sorted(symbols, key=lambda s: -first_price[s])[:15]
    split = dict(zip(rng.permutation(dear)[:5], [2.0, 2.0, 5.0, 2.0, 10.0], strict=True))

    size = rng.normal(0, 0.65, len(symbols))
    traded = dict(zip(symbols, TURNOVER * np.exp(size - np.median(size) - 0.3), strict=True))

    for s in symbols:
        beta = float(np.clip(rng.normal(0.95, 0.3), 0.35, 1.7))
        total = STOCK / np.sqrt(252) * np.exp(rng.normal(0, 0.15))
        own = np.sqrt(max(total**2 - (beta * MARKET) ** 2 - SECTOR**2, (0.55 * total) ** 2))
        night, day, storm = moves(rng, T, own, OWN_NIGHT, 0.45)
        report = int(rng.integers(8, 40))
        reports = [min(report + 62 * i, T - 1) for i in range(8)]
        night[reports] += rng.normal(0, RESULTS * 0.7, 8)
        day[reports] += rng.normal(0, RESULTS * 0.7, 8)
        night = night + beta * market[0] + group[sector[s]][0] + rng.normal(0.0005, 0.0004)
        day = day + beta * market[1] + group[sector[s]][1]
        night, day = night.clip(-0.09, 0.09), day.clip(-0.09, 0.09)

        value = np.cumsum(night + day)
        before = value - day
        # how far a random walk strays on its way from the open to the close
        way = 1.02 * np.sqrt((own * storm) ** 2 + (beta * MARKET * market[2]) ** 2 + SECTOR**2)
        up, down = (np.sqrt(day**2 - 2 * way**2 * np.log(rng.random(T))) for _ in range(2))
        high, low = before + (day + up) / 2, before + (day - down) / 2

        shares = np.ones(T)
        if s in split:
            on = int(rng.integers(60, T - 60))
            shares[on:] = split[s]
            actions.append((s, days[on], "split", split[s]))
        left = np.ones(T)
        if rng.random() < 0.95:
            times = int(rng.choice([1, 1, 1, 2, 3]))
            a_year = min(0.009 * np.exp(rng.normal(0, 0.8)), 0.05)
            months = rng.choice(
                [2, 5, 6, 7, 8, 11], times, replace=False, p=[0.15, 0.1, 0.2, 0.2, 0.25, 0.1]
            )
            for year in (2023, 2024):
                for month in sorted(months):
                    on = next(
                        i
                        for i, d in enumerate(days)
                        if d >= date(year, month, 9 + int(rng.integers(12)))
                    )
                    if shares[on] != shares[on - 1]:
                        continue
                    price = first_price[s] * np.exp(value[on - 1]) * left[on - 1] / shares[on - 1]
                    cash = price * a_year / times
                    cash = round(cash * 2) / 2 if cash > 1 else max(round(cash, 1), 0.1)
                    left[on:] *= 1 - cash / price
                    actions.append((s, days[on], "dividend", cash))

        k = first_price[s] * left / shares
        o, h, lo, c = (tick(np.exp(x) * k) for x in (before, high, low, value))
        h, lo = np.maximum.reduce([o, h, c]), np.minimum.reduce([o, lo, c])
        busy = drift(rng, T, 0.52, 0.5) + 0.33 * np.abs(night + day) / total
        rupees = traded[s] * np.exp(busy)
        worth[s] = np.exp(value + rng.normal(0, 1.0))
        prices.append(
            pl.DataFrame(
                {
                    "date": days,
                    "symbol": s,
                    "open": o,
                    "high": h,
                    "low": lo,
                    "close": c,
                    "volume": np.round(rupees / c),
                }
            )
        )

    actions_table = pl.DataFrame(
        sorted(actions),
        schema={"symbol": pl.Utf8, "ex_date": pl.Date, "kind": pl.Utf8, "value": pl.Float64},
        orient="row",
    )
    return pl.concat(prices), actions_table, index(symbols, worth, days)


def index(symbols: list[str], worth: dict[str, np.ndarray], days: list[date]) -> pl.DataFrame:
    """The biggest companies, looked at twice a year. A newcomer has to be clearly bigger."""
    now = dict.fromkeys(sorted(symbols, key=lambda s: -worth[s][0])[:IN_INDEX], days[0])
    rows: list[tuple[str, date, date | None]] = []
    for day in REVIEWS:
        t = days.index(day)
        for _ in range(2):
            smallest = min(now, key=lambda s: worth[s][t])
            biggest = max(set(symbols) - set(now), key=lambda s: worth[s][t])
            if worth[biggest][t] > 1.1 * worth[smallest][t]:
                rows.append((smallest, now.pop(smallest), day))
                now[biggest] = day
    rows += [(s, start, None) for s, start in now.items()]
    schema = {"symbol": pl.Utf8, "start": pl.Date, "end": pl.Date}
    return pl.DataFrame(rows, schema=schema, orient="row").sort("symbol", "start")


def main() -> None:
    prices, actions, membership = make()
    OUT.mkdir(parents=True, exist_ok=True)
    prices.write_parquet(OUT / "prices.parquet", compression="zstd", compression_level=22)
    actions.write_parquet(OUT / "actions.parquet")
    membership.write_parquet(OUT / "membership.parquet")
    meta = {
        "source": "made up by tools/sample_data.py, not real companies or prices",
        "sample": True,
        "membership_point_in_time": True,
        "membership_until": str(LAST),
    }
    (OUT / "meta.json").write_text(json.dumps(meta, indent=2) + "\n")


if __name__ == "__main__":
    main()
