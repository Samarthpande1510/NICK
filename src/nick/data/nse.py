"""Daily prices from NSE's own files."""

from __future__ import annotations

import csv
import gzip
import io
import time
import urllib.error
import urllib.request
import zipfile
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

import polars as pl

from nick.data.actions import work_out
from nick.data.nifty import Dataset, _actions_frame, read_events, validate

ARCHIVE = "https://nsearchives.nseindia.com/content"
NEW_FORMAT_FROM = date(2024, 7, 8)
SERIES = ("EQ", "BE", "BZ")
OLD = {
    "symbol": "SYMBOL",
    "series": "SERIES",
    "open": "OPEN",
    "high": "HIGH",
    "low": "LOW",
    "close": "CLOSE",
    "volume": "TOTTRDQTY",
}
NEW = {
    "symbol": "TckrSymb",
    "series": "SctySrs",
    "open": "OpnPric",
    "high": "HghPric",
    "low": "LwPric",
    "close": "ClsPric",
    "volume": "TtlTradgVol",
}
COLS = list(OLD)
FORMER = {
    "BAJAUTOFIN": "BAJFINANCE",
    "HEROHONDA": "HEROMOTOCO",
    "IBULHSGFIN": "SAMMAANCAP",
    "IDFCBANK": "IDFCFIRSTB",
    "INFOSYSTCH": "INFY",
    "INFRATEL": "INDUSTOWER",
    "LTI": "LTM",
    "LTIM": "LTM",
    "MCDOWELL-N": "UNITDSPR",
    "MUNDRAPORT": "ADANIPORTS",
    "SESAGOA": "VEDL",
    "SRTRANSFIN": "SHRIRAMFIN",
    "SSLT": "VEDL",
    "TATAGLOBAL": "TATACONSUM",
    "TATAMOTORS": "TMPV",
    "TATATEA": "TATACONSUM",
    "UNIPHOS": "UPL",
    "ZOMATO": "ETERNAL",
}
SETTLED = timedelta(days=7)

Fetch = Callable[[str], bytes]


def day_url(d: date) -> str:
    if d >= NEW_FORMAT_FROM:
        return f"{ARCHIVE}/cm/BhavCopy_NSE_CM_0_0_0_{d:%Y%m%d}_F_0000.csv.zip"
    mon = d.strftime("%b").upper()
    return f"{ARCHIVE}/historical/EQUITIES/{d.year}/{mon}/cm{d:%d}{mon}{d.year}bhav.csv.zip"


def parse_day(text: str) -> list[dict[str, str]]:
    rows = csv.DictReader(io.StringIO(text))
    names = [n.strip() for n in rows.fieldnames or []]
    cols = NEW if "TckrSymb" in names else OLD
    missing = [c for c in cols.values() if c not in names]
    if missing:
        raise ValueError(f"NSE file has no column {', '.join(missing)}")
    out = []
    for r in rows:
        r = {(k or "").strip(): (v or "").strip() for k, v in r.items() if not isinstance(v, list)}
        if r[cols["series"]] in SERIES:
            out.append({k: r[c] for k, c in cols.items()})
    return out


def fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=30) as r:
        data: bytes = r.read()
    return data


def read_day(
    d: date, cache: Path, get: Fetch = fetch, tries: int = 3, wait: float = 1.0
) -> list[dict[str, str]] | None:
    """One day's rows, from the cache or NSE. None when NSE has no file for the day."""
    kept = cache / f"{d.isoformat()}.csv.gz"
    if kept.exists():
        with gzip.open(kept, "rt", newline="") as f:
            return list(csv.DictReader(f))
    for i in range(tries):
        try:
            raw = get(day_url(d))
            break
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            if i == tries - 1:
                raise
        except OSError:
            if i == tries - 1:
                raise
        time.sleep(wait * 2**i)
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        rows = parse_day(z.read(z.namelist()[0]).decode("utf-8-sig"))
    cache.mkdir(parents=True, exist_ok=True)
    part = kept.with_suffix(".part")
    with gzip.open(part, "wt", newline="") as f:
        w = csv.DictWriter(f, COLS)
        w.writeheader()
        w.writerows(rows)
    part.replace(kept)
    return rows


def _closed(cache: Path) -> set[date]:
    f = cache / "no_file.txt"
    return {date.fromisoformat(x) for x in f.read_text().split()} if f.exists() else set()


def _rank(r: dict[str, str]) -> tuple[bool, int]:
    return (r["symbol"] in FORMER, SERIES.index(r["series"]))


def prices(
    symbols: list[str],
    days: list[date],
    cache: Path,
    get: Fetch = fetch,
    workers: int = 4,
    progress: bool = True,
) -> pl.DataFrame:
    want = set(symbols)
    out: list[dict[str, object]] = []
    closed = _closed(cache)
    days = [d for d in days if d not in closed]
    cache.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(workers) as pool, open(cache / "no_file.txt", "a") as none:
        for i, (d, rows) in enumerate(
            zip(days, pool.map(lambda d: read_day(d, cache, get), days), strict=True)
        ):
            if progress and i % 100 == 0:
                print(f"[{i + 1}/{len(days)}] {d}", flush=True)
            if rows is None:
                if d < date.today() - SETTLED:
                    print(d, file=none, flush=True)
                continue
            best: dict[str, dict[str, str]] = {}
            for r in rows:
                s = FORMER.get(r["symbol"], r["symbol"])
                if s in want and (s not in best or _rank(r) < _rank(best[s])):
                    best[s] = r
            for s, r in best.items():
                out.append({"date": d, "symbol": s, **{c: float(r[c]) for c in COLS[2:]}})
    schema = {"date": pl.Date, "symbol": pl.Utf8, **dict.fromkeys(COLS[2:], pl.Float64)}
    return pl.DataFrame(out, schema=schema).sort("symbol", "date")


def replace_prices(
    ds: Dataset, cache: Path, get: Fetch = fetch, workers: int = 4, progress: bool = True
) -> Dataset:
    """Take every price from NSE, and keep Yahoo for the splits and dividends."""
    failed: list[str] = ds.meta.get("failed", [])
    wanted = sorted(set(ds.prices["symbol"].unique()) | {f.split(":")[0] for f in failed})
    first, last = ds.prices["date"].min(), ds.prices["date"].max()
    assert isinstance(first, date) and isinstance(last, date)
    if start := ds.meta.get("start"):
        first = min(first, date.fromisoformat(start))
    days = [first + timedelta(days=i) for i in range((last - first).days + 1)]
    new = prices(wanted, days, cache, get=get, workers=workers, progress=progress)
    acts, problems = work_out(new, ds.prices, ds.actions, read_events())
    actions = _actions_frame(acts)
    found = set(new["symbol"].unique())
    meta = {
        **ds.meta,
        "source": "prices from NSE's daily files, splits and dividends from Yahoo Finance and NSE",
        "prices_from": "nse",
        "failed": [f"{s}: not in NSE's files" for s in wanted if s not in found],
        "notes": ["prices are raw; use the actions table for point-in-time adjustment"],
        "issues": problems + [f"{i.symbol} {i.date}: {i.problem}" for i in validate(new, actions)],
    }
    return Dataset(new, actions, ds.membership, meta)
