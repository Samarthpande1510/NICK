"""NIFTY 50 daily data: download, validate, store as Parquet, load as a Panel."""

from __future__ import annotations

import csv
import io
import json
import math
import urllib.request
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from fractions import Fraction
from importlib.resources import files
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from nick.data.adjust import CorporateAction, cumulative_factor, unadjust_splits
from nick.panel import Action, Ending, Panel

CONSTITUENTS_URL = "https://www.niftyindices.com/IndexConstituent/ind_nifty50list.csv"
SAMPLE = Path(str(files("nick.data"))) / "sample"
PRICE_COLS = ["open", "high", "low", "close", "volume"]


@dataclass
class Issue:
    symbol: str
    date: date | None
    problem: str


@dataclass
class Dataset:
    prices: pl.DataFrame
    actions: pl.DataFrame
    membership: pl.DataFrame
    meta: dict[str, Any] = field(default_factory=dict)

    @property
    def point_in_time_membership(self) -> bool:
        return bool(self.meta.get("membership_point_in_time", False))


def parse_constituents(text: str) -> list[str]:
    rows = list(csv.DictReader(io.StringIO(text)))
    key = next(k for k in rows[0] if k.strip().lower() == "symbol")
    return sorted(r[key].strip() for r in rows if r[key].strip())


def fetch_constituents(url: str = CONSTITUENTS_URL) -> list[str]:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 nick-data"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return parse_constituents(r.read().decode("utf-8-sig"))


def membership_from_changes(current: list[str], changes: pl.DataFrame, start: date) -> pl.DataFrame:
    members = {s: None for s in current}
    open_since: dict[str, date | None] = dict.fromkeys(current)
    rows: list[dict[str, Any]] = []
    for ch in changes.sort("date", descending=True).iter_rows(named=True):
        d, added, removed = ch["date"], ch["added"], ch["removed"]
        if added in members:
            rows.append({"symbol": added, "start": d, "end": open_since.get(added)})
            members.pop(added)
        if removed:
            members[removed] = None
            open_since[removed] = d
    for s in members:
        rows.append({"symbol": s, "start": start, "end": open_since.get(s)})
    rows = [
        {**r, "start": max(r["start"], start)} for r in rows if r["end"] is None or r["end"] > start
    ]
    return pl.DataFrame(rows, schema={"symbol": pl.Utf8, "start": pl.Date, "end": pl.Date}).sort(
        "symbol", "start"
    )


MEMBERSHIP_SCHEMA = {"symbol": pl.Utf8, "start": pl.Date, "end": pl.Date}
BUILTIN_MEMBERSHIP_UNTIL = date(2026, 12, 27)
FIRST_BUILTIN_LAST_CHANGE = date(2025, 4, 1)
FIRST_BUILTIN_UNTIL = date(2025, 8, 31)


def read_membership(path: Path | None = None) -> pl.DataFrame:
    text = (
        path.read_text(encoding="utf-8")
        if path
        else files("nick.data").joinpath("nifty50_membership.csv").read_text(encoding="utf-8")
    )
    rows = list(csv.DictReader(io.StringIO(text)))
    return pl.DataFrame(
        [
            {
                "symbol": r["symbol"],
                "start": date.fromisoformat(r["start"]),
                "end": date.fromisoformat(r["end"]) if r["end"] else None,
            }
            for r in rows
        ],
        schema=MEMBERSHIP_SCHEMA,
    )


def clip_membership(m: pl.DataFrame, start: date) -> pl.DataFrame:
    m = m.filter(pl.col("end").is_null() | (pl.col("end") > start))
    return m.with_columns(
        pl.when(pl.col("start") < start)
        .then(pl.lit(start))
        .otherwise(pl.col("start"))
        .alias("start")
    ).sort("symbol", "start")


def compare_with_today(m: pl.DataFrame, today: list[str]) -> tuple[list[str], list[str]]:
    open_now = set(m.filter(pl.col("end").is_null())["symbol"].to_list())
    return sorted(set(today) - open_now), sorted(open_now - set(today))


EVENT_SCHEMA = {
    "symbol": pl.Utf8,
    "date": pl.Date,
    "kind": pl.Utf8,
    "into": pl.Utf8,
    "ratio": pl.Float64,
    "cash": pl.Float64,
}


def read_events(path: Path | None = None) -> pl.DataFrame:
    """Corporate actions that Yahoo doesn't list or gets wrong. A dividend of 0 wasn't paid."""
    src = path or files("nick.data").joinpath("nifty50_events.csv")
    rows = list(csv.DictReader(io.StringIO(src.read_text(encoding="utf-8"))))
    return pl.DataFrame(
        [
            {
                "symbol": r["symbol"],
                "date": date.fromisoformat(r["date"]),
                "kind": r["kind"],
                "into": r["into"] or None,
                "ratio": float(Fraction(r["ratio"])) if r["ratio"] else None,
                "cash": float(r["cash"]) if r["cash"] else None,
            }
            for r in rows
        ],
        schema=EVENT_SCHEMA,
    )


def demergers(prices: pl.DataFrame, events: pl.DataFrame) -> list[CorporateAction]:
    """The demergers that Yahoo's prices still show as a fall."""
    out = []
    for e in events.filter(pl.col("kind") == "demerger").iter_rows(named=True):
        p = prices.filter(pl.col("symbol") == e["symbol"]).sort("date")
        p = p.with_columns(pl.col("close").shift(1).alias("before")).drop_nulls("before")
        p = p.filter(pl.col("date") >= e["date"])
        if p.is_empty():
            continue
        day = p.row(0, named=True)
        drop = day["before"] - day["open"]
        if drop > 0.05 * day["before"]:
            out.append(CorporateAction(e["symbol"], day["date"], "demerger", drop))
    return out


def _from_yahoo(
    symbol: str, start: date, end: date | None
) -> tuple[pl.DataFrame, list[CorporateAction]]:
    import yfinance as yf  # type: ignore[import-untyped]

    h = yf.Ticker(f"{symbol}.NS").history(start=start, end=end, auto_adjust=False, actions=True)
    if h.empty:
        return pl.DataFrame(), []
    dates = [ts.date() for ts in h.index]
    splits = [(d, float(r)) for d, r in zip(dates, h["Stock Splits"], strict=True) if r and r > 0]
    divs = [(d, float(v)) for d, v in zip(dates, h["Dividends"], strict=True) if v and v > 0]
    raw = {
        c: unadjust_splits(h[c.capitalize()].to_numpy(dtype=float), dates, splits)
        for c in PRICE_COLS[:4]
    }
    vol = h["Volume"].to_numpy(dtype=float).copy()
    for ex, r in splits:
        vol[np.array([d < ex for d in dates])] /= r
    df = pl.DataFrame({"date": dates, "symbol": symbol, **raw, "volume": vol})
    acts = [CorporateAction(symbol, d, "split", r) for d, r in splits]
    for d, v in divs:
        later = math.prod(r for ex, r in splits if ex >= d)
        acts.append(CorporateAction(symbol, d, "dividend", v * later))
    return df, acts


def _actions_frame(actions: list[CorporateAction]) -> pl.DataFrame:
    return pl.DataFrame(
        [
            {"symbol": a.symbol, "ex_date": a.ex_date, "kind": a.kind, "value": a.value}
            for a in actions
        ],
        schema={"symbol": pl.Utf8, "ex_date": pl.Date, "kind": pl.Utf8, "value": pl.Float64},
    )


def download(
    symbols: list[str],
    start: date,
    end: date | None = None,
    changes: pl.DataFrame | None = None,
    progress: bool = True,
    membership: pl.DataFrame | None = None,
) -> Dataset:
    if changes is not None:
        membership = membership_from_changes(symbols, changes, start)
    if membership is not None:
        membership = clip_membership(membership, start)
        symbols = sorted(set(membership["symbol"].to_list()))
        ev = read_events().filter(pl.col("symbol").is_in(symbols) & (pl.col("date") > start))
        symbols = sorted(set(symbols) | set(ev["into"].drop_nulls().to_list()))
    frames, actions, failed = [], [], []
    for i, s in enumerate(symbols, 1):
        if progress:
            print(f"[{i}/{len(symbols)}] {s}", flush=True)
        try:
            df, acts = _from_yahoo(s, start, end)
        except (OSError, ValueError, KeyError, RuntimeError) as e:
            failed.append(f"{s}: {e}")
            continue
        if df.is_empty():
            failed.append(f"{s}: no data")
            continue
        frames.append(df)
        actions += acts
    prices = pl.concat(frames).sort("symbol", "date") if frames else pl.DataFrame()
    if frames:
        actions += demergers(prices, read_events())
    acts_df = _actions_frame(actions)
    pit = membership is not None
    if membership is None:
        membership = pl.DataFrame(
            {"symbol": symbols, "start": [start] * len(symbols), "end": [None] * len(symbols)},
            schema={"symbol": pl.Utf8, "start": pl.Date, "end": pl.Date},
        )
    meta = {
        "source": "Yahoo Finance via yfinance (split adjustment removed)",
        "downloaded_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "start": start.isoformat(),
        "end": end.isoformat() if end else None,
        "symbols": symbols,
        "failed": failed,
        "membership_point_in_time": pit,
        "dividends": "as paid",
        "notes": [
            "prices are raw; use the actions table for point-in-time adjustment",
            "Yahoo data is the latest vintage: past bars may have been corrected since",
        ],
    }
    return Dataset(prices, acts_df, membership, meta)


def validate(prices: pl.DataFrame, actions: pl.DataFrame | None = None) -> list[Issue]:
    issues: list[Issue] = []
    checks = [
        (pl.col("close") <= 0, "non-positive close"),
        (pl.col("open") <= 0, "non-positive open"),
        (pl.col("high") < pl.max_horizontal("open", "close"), "high below open/close"),
        (pl.col("low") > pl.min_horizontal("open", "close"), "low above open/close"),
        (pl.col("volume") < 0, "negative volume"),
        (
            pl.any_horizontal(pl.col(PRICE_COLS).is_nan() | pl.col(PRICE_COLS).is_null()),
            "missing value",
        ),
    ]
    for cond, msg in checks:
        for r in prices.filter(cond).select("symbol", "date").iter_rows():
            issues.append(Issue(r[0], r[1], msg))
    dup = prices.group_by("symbol", "date").len().filter(pl.col("len") > 1)
    for r in dup.iter_rows():
        issues.append(Issue(r[0], r[1], "duplicate date"))
    jumps = (
        prices.sort("symbol", "date")
        .with_columns(
            (pl.col("close") / pl.col("close").shift(1).over("symbol") - 1).abs().alias("move")
        )
        .filter(pl.col("move") > 0.4)
    )
    if actions is not None:
        known = actions.filter(pl.col("kind") != "dividend")
        jumps = jumps.join(
            known, left_on=["symbol", "date"], right_on=["symbol", "ex_date"], how="anti"
        )
    for r in jumps.select("symbol", "date", "move").iter_rows():
        issues.append(Issue(r[0], r[1], f"close moved {r[2]:.0%} in one day (split or bad print?)"))
    return issues


def save(ds: Dataset, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    ds.prices.write_parquet(out / "prices.parquet")
    ds.actions.write_parquet(out / "actions.parquet")
    ds.membership.write_parquet(out / "membership.parquet")
    (out / "meta.json").write_text(json.dumps(ds.meta, indent=2, default=str))


def load(path: Path) -> Dataset:
    return Dataset(
        pl.read_parquet(path / "prices.parquet"),
        pl.read_parquet(path / "actions.parquet"),
        pl.read_parquet(path / "membership.parquet"),
        json.loads((path / "meta.json").read_text()),
    )


def to_panel(ds: Dataset) -> Panel:
    dates = sorted(ds.prices["date"].unique().to_list())
    symbols = sorted(ds.prices["symbol"].unique().to_list())
    di = {d: i for i, d in enumerate(dates)}
    si = {s: j for j, s in enumerate(symbols)}
    T, S = len(dates), len(symbols)
    fields = {c: np.full((T, S), np.nan) for c in PRICE_COLS}
    rows = np.array([di[d] for d in ds.prices["date"].to_list()], dtype=np.int64)
    cols = np.array([si[s] for s in ds.prices["symbol"].to_list()], dtype=np.int64)
    for c in PRICE_COLS:
        fields[c][rows, cols] = ds.prices[c].cast(pl.Float64).fill_null(np.nan).to_numpy()
    fields["vwap"] = (fields["high"] + fields["low"] + fields["close"]) / 3
    member = np.zeros((T, S), dtype=bool)
    day = np.array(dates, dtype="datetime64[D]")
    for m in ds.membership.iter_rows(named=True):
        col = si.get(m["symbol"])
        if col is None:
            continue
        inside = day >= np.datetime64(m["start"], "D")
        if m["end"] is not None:
            inside &= day < np.datetime64(m["end"], "D")
        member[inside, col] = True
    actions: list[Action] = []
    for sym in symbols:
        j = si[sym]
        acts = [
            CorporateAction(sym, r["ex_date"], r["kind"], r["value"])
            for r in ds.actions.filter(pl.col("symbol") == sym).iter_rows(named=True)
        ]
        if not acts:
            continue
        factor = cumulative_factor(fields["close"][:, j], dates, acts)
        splits = cumulative_factor(fields["close"][:, j], dates, acts, total_return=False)
        for i in np.flatnonzero(np.diff(factor) != 0) + 1:
            actions.append(
                Action(
                    j, int(i), float(factor[i] / factor[i - 1]), float(splits[i] / splits[i - 1])
                )
            )
    endings: list[Ending] = []
    ends = read_events().filter(pl.col("kind").is_in(["merged", "delisted"]))
    if ds.meta.get("own"):
        ends = ends.clear()  # the same symbol can be another company here
    for e in ends.iter_rows(named=True):
        gone = si.get(e["symbol"])
        first = next((i for i, d in enumerate(dates) if d >= e["date"]), None)
        if gone is not None and first is not None:
            into = si.get(e["into"]) if e["into"] else None
            endings.append(Ending(gone, first, into, e["ratio"] or 1.0, e["cash"]))
    return Panel(dates, symbols, fields, member, {}, actions, endings)
