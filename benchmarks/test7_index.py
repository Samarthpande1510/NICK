"""Test 7: rebuild NSE's NIFTY50 Equal Weight index from NICK's data.

Run: python benchmarks/test7_index.py data/nifty50_paper_2026-12-28 --index data/index_cache
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import statistics
import time
import urllib.error
import urllib.request
from calendar import monthrange
from copy import copy
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import polars as pl
from test5_real import FILES as NOW

HERE = Path(__file__).resolve().parent
URL = "https://nsearchives.nseindia.com/content/indices/ind_close_all_{:%d%m%Y}.csv"
NAME = "nifty50 equal weight"
# this test runs on the dataset as it was before its member dates were corrected
FILES = NOW | {
    "membership.parquet": "e3f7e7f7f4534034105c46572c654e902d51a05bd54f0edbbf421ba5a5351aa8"
}
QUARTERS = (3, 6, 9, 12)
START = date(2017, 4, 1)
BIG = 0.0005  # a daily difference worth explaining

# NSE's factsheet of this day; its returns are typed into factsheet.csv next to the index files
FACTSHEET_DAY = date(2026, 11, 30)

# Found by the first run. Days on which our member list changes, and when NSE really changed the
# index: https://niftyindices.com/Press_Release/ and its rule for scheduled changes.
REAL_DATES = {
    date(2017, 5, 29): date(2017, 5, 26),
    date(2017, 10, 3): date(2017, 9, 29),
    date(2018, 10, 1): date(2018, 9, 28),
    date(2019, 4, 1): date(2019, 3, 29),
    date(2019, 8, 27): date(2019, 9, 27),
    date(2023, 7, 1): date(2023, 7, 13),
    date(2024, 10, 1): date(2024, 9, 30),
    date(2025, 4, 1): date(2025, 3, 28),
}
SPECIAL = "special dividend for one side only: "
CAUSES = {
    date(2020, 3, 23): SPECIAL + "BPCL",
    date(2020, 7, 6): SPECIAL + "ITC",
    date(2022, 6, 15): SPECIAL + "TATASTEEL",
    date(2022, 6, 30): SPECIAL + "BAJAJ-AUTO",
    date(2022, 7, 4): SPECIAL + "JSWSTEEL",
    date(2022, 7, 21): SPECIAL + "TECHM",
    date(2025, 11, 12): "first trading day of the company split off from Tata Motors",
}
SKIPPED = (2020, 3)  # put off because of Covid, ind_prs23032020.pdf and ind_prs13052020.pdf


def fetch(days: list[date], cache: Path) -> dict[date, float]:
    cache.mkdir(parents=True, exist_ok=True)
    out = {}
    for d in days:
        f = cache / f"{d}.csv"
        if not f.exists():
            req = urllib.request.Request(URL.format(d), headers={"User-Agent": "Mozilla/5.0"})
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    f.write_bytes(r.read())
            except urllib.error.HTTPError as e:
                if e.code != 404:
                    raise
                f.write_bytes(b"")
            time.sleep(0.2)
        for row in csv.reader(io.StringIO(f.read_text("utf-8", "replace"))):
            if row and row[0].strip().lower() == NAME:
                out[d] = float(row[5])
    return out


def special_from(d: date) -> float:
    if d >= date(2022, 6, 29):
        return 0.02
    return 0.05 if d >= date(2018, 8, 1) else 0.10


def change_day(year: int, month: int, days: list[date]) -> date | None:
    """The day a quarter's new weights start."""
    last = date(year, month, monthrange(year, month)[1])
    if last > days[-1]:
        return None
    if year >= 2021:
        return max(d for d in days if d <= last)
    thursday = last - timedelta(days=(last.weekday() - 3) % 7)
    expiry = max(d for d in days if d <= thursday)
    return min(d for d in days if d > expiry)


class Data:
    def __init__(self, folder: Path) -> None:
        for name, want in FILES.items():
            got = hashlib.sha256((folder / name).read_bytes()).hexdigest()
            assert got == want, f"{name} is not the frozen file"
        prices = pl.read_parquet(folder / "prices.parquet")
        self.actions = pl.read_parquet(folder / "actions.parquet")
        self.members = pl.read_parquet(folder / "membership.parquet").rows()
        wide = prices.pivot(on="symbol", index="date", values="close").sort("date")
        self.days: list[date] = wide["date"].to_list()
        self.symbols = [c for c in wide.columns if c != "date"]
        self.close = wide.select(pl.exclude("date").forward_fill()).to_numpy()
        self.traded = wide.select(pl.exclude("date").is_not_null()).to_numpy()

    def returns(self) -> tuple[np.ndarray, np.ndarray]:
        """Each day's growth without ordinary dividends, and the ordinary dividends."""
        row = {d: i for i, d in enumerate(self.days)}
        col = {s: j for j, s in enumerate(self.symbols)}
        growth = np.ones_like(self.close)
        growth[1:] = self.close[1:] / self.close[:-1]
        paid = np.zeros_like(self.close)
        factor = np.ones_like(self.close)
        for a in self.actions.sort("ex_date", "symbol").iter_rows(named=True):
            i = row.get(a["ex_date"]) or next(
                (k for k, d in enumerate(self.days) if d >= a["ex_date"]), None
            )
            j = col.get(a["symbol"])
            if not i or j is None or np.isnan(self.close[i - 1, j]):
                continue
            before = self.close[i - 1, j]
            if a["kind"] == "split":
                factor[i, j] *= a["value"]
            elif a["kind"] == "dividend" and a["value"] / before < special_from(a["ex_date"]):
                paid[i, j] += a["value"] / before
            else:
                factor[i, j] *= before / (before - a["value"])
        return growth * factor, paid

    def on(self, d: date) -> list[int]:
        return sorted(
            self.symbols.index(s)
            for s, start, end in self.members
            if start <= d and (end is None or d < end)
        )


def with_real_dates(data: Data) -> Data:
    out = copy(data)
    out.members = [
        (s, REAL_DATES.get(a, a), REAL_DATES.get(b, b) if b else None) for s, a, b in data.members
    ]
    return out


def rebuild(data: Data, calendar: bool = False) -> pl.DataFrame:
    """With `calendar`, use what NSE seems to have done and not only what its rules say."""
    days = data.days
    growth, paid = data.returns()
    changes = {
        change_day(y, m, days)
        for y in range(days[0].year, days[-1].year + 1)
        for m in QUARTERS
        if not (calendar and (y, m) == SKIPPED)
    }
    held: list[int] = []
    w = np.zeros(len(data.symbols))
    rows = []
    for i in range(5, len(days)):
        lag = 5 if calendar and days[i].year < 2021 else 3
        now = data.on(days[i])
        if now != held or days[i] in changes:
            # equal money at the close `lag` days before, then drift to last night's close
            w = np.zeros(len(data.symbols))
            w[now] = np.prod(growth[i - lag + 1 : i, now], axis=0)
            w /= w.sum()
            held = now
        price = float(w @ np.nan_to_num(growth[i]))
        rows.append(
            {
                "date": days[i],
                "price": price - 1,
                "total": price - 1 + float(w @ paid[i]),
                "members": len(now),
                "missing": int((~data.traded[i, now]).sum()),
            }
        )
        w = w * np.nan_to_num(growth[i])
        w /= w.sum()
    return pl.DataFrame(rows)


def per_year(r: list[float], start: date, end: date) -> float:
    return float(np.prod(1 + np.array(r))) ** (365.25 / (end - start).days) - 1


def compare(ours: pl.DataFrame, index: dict[date, float]) -> pl.DataFrame:
    theirs = pl.DataFrame({"date": list(index), "level": list(index.values())}).sort("date")
    both = ours.join(theirs, on="date", how="left").filter(pl.col("date") >= min(index))
    # a day without an index file is joined to the next one
    both = both.with_columns(pl.col("level").is_not_null().shift(1).cum_sum().alias("step"))
    out = both.group_by("step", maintain_order=True).agg(
        pl.col("date").last(),
        ((1 + pl.col("price")).product() - 1).alias("ours"),
        pl.col("level").last(),
    )
    out = out.with_columns((pl.col("level") / pl.col("level").shift(1) - 1).alias("theirs"))
    return (
        out.drop_nulls("theirs")
        .with_columns((pl.col("ours") - pl.col("theirs")).alias("gap"))
        .select("date", "ours", "theirs", "gap")
    )


def summary(c: pl.DataFrame, first: date) -> list[dict[str, object]]:
    rows = []
    spans = [("whole", c, first)]
    before = first
    for y in range(c["date"][0].year, c["date"][-1].year + 1):
        part = c.filter(pl.col("date").dt.year() == y)
        spans.append((str(y), part, before))
        before = part["date"][-1]
    for name, part, start in spans:
        ours, theirs = part["ours"].to_list(), part["theirs"].to_list()
        if name == "whole":
            a, b = (per_year(x, start, part["date"][-1]) for x in (ours, theirs))
        else:
            a, b = (float(np.prod(1 + np.array(x))) - 1 for x in (ours, theirs))
        gaps = part["gap"].to_list()
        rows.append(
            {
                "period": name,
                "days": len(gaps),
                "gap_points": round((a - b) * 100, 3),
                "median_daily": round(statistics.median(map(abs, gaps)) * 100, 4),
                "largest_daily": round(max(map(abs, gaps)) * 100, 3),
                "tracking_error": round(statistics.stdev(gaps) * 252**0.5 * 100, 3),
                "correlation": round(float(np.corrcoef(ours, theirs)[0, 1]), 6),
            }
        )
    return rows


def factsheet(ours: pl.DataFrame, file: Path) -> list[dict[str, object]]:
    """The file has a line `years,version,return` for each number, with version price or total."""
    rows: list[dict[str, object]] = []
    if not file.exists():
        return rows
    for line in csv.DictReader(io.StringIO(file.read_text())):
        years, theirs = int(line["years"]), float(line["return"])
        start = FACTSHEET_DAY.replace(year=FACTSHEET_DAY.year - years)
        part = ours.filter((pl.col("date") > start) & (pl.col("date") <= FACTSHEET_DAY))
        r = part[line["version"]].to_list()
        name = f"{line['version']}, {years} years"
        got = (float(np.prod(1 + np.array(r))) ** (1 / years) - 1) * 100
        rows.append({"period": name, "gap_points": round(got - theirs, 2)})
    return rows


def explain(*runs: dict[date, float]) -> list[dict[str, object]]:
    rows = []
    for d in runs[0]:
        plan, dates, real = (r[d] for r in runs)
        if max(abs(plan), abs(real)) <= BIG:
            continue
        if abs(real) > BIG:
            cause = CAUSES.get(d, "unexplained")
        else:
            cause = "wrong date in our member list" if abs(dates) <= BIG else "NSE's calendar"
        points = [round(g * 100, 3) for g in (plan, dates, real)]
        names = ("as_planned", "dates_fixed", "real_calendar")
        rows.append({"date": d, **dict(zip(names, points, strict=True)), "cause": cause})
    return rows


def show(rows: list[dict[str, object]]) -> None:
    with pl.Config(tbl_rows=-1, tbl_cols=-1, tbl_hide_dataframe_shape=True):
        print(pl.DataFrame(rows))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("data", type=Path)
    ap.add_argument("--index", type=Path, required=True, help="folder for NSE's daily index files")
    args = ap.parse_args()
    data = Data(args.data)
    index = fetch([d for d in data.days if d >= START], args.index)
    fixed = with_real_dates(data)
    runs = {
        "as planned": rebuild(data),
        "dates fixed": rebuild(fixed),
        "dates fixed, real calendar": rebuild(fixed, calendar=True),
    }
    rows, sheet, gaps = [], [], {}
    for name, ours in runs.items():
        c = compare(ours, index)
        rows += [{"run": name, **r} for r in summary(c, min(index))]
        sheet += [{"run": name, **r} for r in factsheet(ours, args.index / "factsheet.csv")]
        gaps[name] = dict(c.select("date", "gap").rows())
        big = sum(abs(g) > BIG for g in gaps[name].values())
        print(f"{name}: {big} of {len(c)} days differ by more than {BIG * 100} points")
    show(rows)
    show(sheet)
    pl.DataFrame(rows).write_csv(HERE / "results/test7_index.csv")
    if sheet:
        pl.DataFrame(sheet).write_csv(HERE / "results/test7_factsheet.csv")
    pl.DataFrame(explain(*gaps.values())).write_csv(HERE / "results/test7_big_days.csv")


if __name__ == "__main__":
    main()
