"""Your own prices, from CSV files."""

from __future__ import annotations

import csv
import math
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import polars as pl

from nick.data.nifty import MEMBERSHIP_SCHEMA, PRICE_COLS, Dataset, validate

NAMES = {
    "date": ("date", "day", "timestamp", "datetime", "time", "trade date"),
    "symbol": ("symbol", "ticker", "stock", "code"),
    "open": ("open", "open price"),
    "high": ("high", "high price"),
    "low": ("low", "low price"),
    "close": ("close", "close price", "close/last", "price"),
    "volume": ("volume", "vol", "shares traded", "total traded quantity"),
    "start": ("start", "from", "added"),
    "end": ("end", "to", "until", "removed"),
    "ratio": ("ratio", "split"),
    "amount": ("amount", "dividend"),
}
DATE_FORMATS = [
    "%Y-%m-%d",
    "%Y/%m/%d",
    "%Y%m%d",
    "%d-%b-%Y",
    "%d %b %Y",
    "%b %d, %Y",
    "%d-%m-%Y",
    "%m-%d-%Y",
    "%d/%m/%Y",
    "%m/%d/%Y",
    "%d.%m.%Y",
]
EMPTY = ("", "-", "na", "n/a", "nan", "null", "none")
MIDNIGHT = r"^(\d{4}-\d{2}-\d{2})[T ]00:00(:00(\.0+)?)?(Z|[+-]\d{2}:?\d{2})?$"
NUMBER = r"^[+-]?(\d+|\d{1,3}(,\d{2,3})*,\d{3})?(\.\d*)?([eE][+-]?\d+)?$"
LINE = "_line"


class CsvError(ValueError):
    pass


@dataclass(frozen=True)
class Files:
    prices: Path
    members: Path | None = None
    splits: Path | None = None
    dividends: Path | None = None


def _clean(name: str) -> str:
    return " ".join(name.replace("_", " ").replace(".", " ").lower().split())


def _some(lines: list[int]) -> str:
    more = f" and {len(lines) - 5} more" if len(lines) > 5 else ""
    return ("line " if len(lines) == 1 else "lines ") + ", ".join(map(str, lines[:5])) + more


def read_table(path: Path, need: list[str], optional: list[str] | None = None) -> pl.DataFrame:
    """The wanted columns as text, whatever their order, plus the line each row is on."""
    if not path.is_file():
        raise CsvError(f"{path}: there is no such file")
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        raise CsvError(f"{path}: this isn't a CSV text file; save it as CSV UTF-8") from None
    first = next((x for x in text.splitlines() if x.strip()), "")
    sep = max(",;\t|", key=first.count)
    rows = csv.reader(text.splitlines(keepends=True), delimiter=sep, skipinitialspace=True)
    head: list[str] | None = None
    body: list[list[str]] = []
    lines: list[int] = []
    for row in rows:
        if not any(x.strip() for x in row):
            continue
        if head is None:
            head = [_clean(x) for x in row]
        elif len(row) != len(head):
            raise CsvError(
                f"{path}: line {rows.line_num} has {len(row)} values, "
                f"but the first line has {len(head)} columns"
            )
        else:
            body.append(row)
            lines.append(rows.line_num)
    if head is None:
        raise CsvError(f"{path}: the file is empty")
    out: dict[str, list[str]] = {}
    for col in need + (optional or []):
        at = [i for i, h in enumerate(head) if h in NAMES[col]]
        if len(at) > 1:
            both = " and ".join(f"`{head[i]}`" for i in at)
            raise CsvError(f"{path}: {both} could both be the {col} column; rename one of them")
        if at:
            out[col] = [r[at[0]].strip() for r in body]
        elif col in need:
            raise CsvError(f"{path}: no `{col}` column; the file has {', '.join(head)}")
    if not body:
        raise CsvError(f"{path}: the file has a first line but no rows")
    df = pl.DataFrame(out, schema=dict.fromkeys(out, pl.Utf8))
    return df.with_columns(pl.Series(LINE, lines, dtype=pl.Int64))


def _dates(df: pl.DataFrame, col: str, path: Path, optional: bool = False) -> pl.DataFrame:
    text = pl.col(col)
    df = df.with_columns(
        pl.when(text.str.to_lowercase().is_in(EMPTY))
        .then(None)
        .otherwise(text.str.replace(MIDNIGHT, "$1"))
        .alias(col)
    )
    empty = df.filter(text.is_null())
    if empty.height and not optional:
        raise CsvError(f"{path}: no {col} on {_some(empty[LINE].to_list())}")
    given = df.filter(text.is_not_null())
    if given.is_empty():
        return df.with_columns(text.cast(pl.Date))
    timed = given.filter(text.str.contains(r"\d:\d"))
    if timed.height:
        raise CsvError(
            f"{path}: `{timed[col][0]}` on line {timed[LINE][0]} has a time of day; "
            "NICK needs one row per day, with only the date"
        )
    tries = []
    for f in DATE_FORMATS:
        s = given[col].str.to_date(f, strict=False)
        # %Y also reads 24, as the year 24
        ok = (s.is_not_null() & s.dt.year().is_between(1800, 2200)).fill_null(False)
        tries.append((f, s, ok))
    fits = [(f, s) for f, s, ok in tries if ok.all()]
    if not fits:
        nearest = max(tries, key=lambda t: t[2].sum())[2]
        bad = given.filter(~nearest)
        raise CsvError(
            f"{path}: can't read the {col} `{bad[col][0]}` on line {bad[LINE][0]}; "
            "write every date the same way, like 2024-01-31"
        )
    if any(not s.equals(fits[0][1]) for _, s in fits[1:]):
        raise CsvError(
            f"{path}: `{given[col][0]}` could be day first or month first; "
            "write the dates like 2024-01-31"
        )
    f = fits[0][0]
    return df.with_columns(text.str.to_date(f, strict=False))


def _numbers(df: pl.DataFrame, cols: list[str], path: Path) -> pl.DataFrame:
    for col in cols:
        text = pl.col(col).str.replace_all(r"[₹$€£\s]", "")
        df = df.with_columns(
            pl.when(text.str.to_lowercase().is_in(EMPTY)).then(None).otherwise(text).alias(col)
        )
        size = pl.lit(1.0)
        if col == "volume":
            last = pl.col(col).str.slice(-1).str.to_uppercase()
            size = (
                pl.when(last == "K")
                .then(1e3)
                .when(last == "M")
                .then(1e6)
                .when(last == "B")
                .then(1e9)
                .otherwise(1.0)
            )
        plain = pl.col(col).str.replace(r"[KkMmBb]$", "") if col == "volume" else pl.col(col)
        value = plain.str.replace_all(",", "").cast(pl.Float64, strict=False) * size
        ok = plain.str.contains(NUMBER) & value.is_finite()
        bad = df.filter(pl.col(col).is_not_null() & ~ok.fill_null(False))
        if bad.height:
            raise CsvError(
                f"{path}: can't read the {col} `{bad[col][0]}` on line {bad[LINE][0]}; "
                "write numbers like 1234.50"
            )
        df = df.with_columns(value.alias(col))
    return df


def _symbols(df: pl.DataFrame, path: Path) -> pl.DataFrame:
    empty = df.filter(pl.col("symbol") == "")
    if empty.height:
        raise CsvError(f"{path}: no symbol on {_some(empty[LINE].to_list())}")
    return df


def _once(df: pl.DataFrame, path: Path) -> None:
    twice = df.filter(pl.struct("symbol", "date").is_duplicated()).sort("symbol", "date", LINE)
    if twice.height:
        r = twice.row(0, named=True)
        same = twice.filter((pl.col("symbol") == r["symbol"]) & (pl.col("date") == r["date"]))
        raise CsvError(
            f"{path}: {r['symbol']} has {same.height} rows for {r['date']} "
            f"({_some(same[LINE].to_list())}); keep one row per stock per day"
        )


def read_prices(path: Path) -> tuple[pl.DataFrame, list[str]]:
    """One CSV with every stock, or a folder with one CSV per stock."""
    if path.is_dir():
        found = sorted(p for p in path.iterdir() if p.suffix.lower() == ".csv")
        if not found:
            raise CsvError(f"{path}: this folder has no .csv files")
    else:
        found = [path]
    frames, notes = [], []
    no_volume = []
    for f in found:
        df = read_table(f, ["date", *PRICE_COLS[:4]], ["symbol", "volume"])
        if "symbol" not in df.columns:
            df = df.with_columns(pl.lit(f.stem).alias("symbol"))
        if "volume" not in df.columns:
            df = df.with_columns(pl.lit("").alias("volume"))
            no_volume.append(f.name)
        df = _numbers(_dates(_symbols(df, f), "date", f), PRICE_COLS, f)
        low = df.filter(pl.any_horizontal(pl.col(PRICE_COLS[:4]) <= 0))
        if low.height:
            raise CsvError(f"{f}: a price of zero or less on {_some(low[LINE].to_list())}")
        _once(df, f)
        df = df.filter(~pl.all_horizontal(pl.col(PRICE_COLS[:4]).is_null()))
        frames.append(df.select("date", "symbol", *PRICE_COLS))
    prices = pl.concat(frames).sort("symbol", "date")
    if prices.is_empty():
        raise CsvError(f"{path}: no row has a price")
    both = prices.filter(pl.struct("symbol", "date").is_duplicated())
    if both.height:
        raise CsvError(f"{path}: {both['symbol'][0]} is in more than one file, for the same days")
    if no_volume:
        notes.append(f"no volume in {', '.join(no_volume[:5])}, so rules on volume never fire")
    return prices, notes


def read_members(path: Path) -> pl.DataFrame:
    """When each stock was in the universe. `end` is the first day it is out."""
    df = _symbols(read_table(path, ["symbol", "start", "end"]), path)
    df = _dates(_dates(df, "start", path), "end", path, optional=True)
    wrong = df.filter(pl.col("end") <= pl.col("start"))
    if wrong.height:
        raise CsvError(f"{path}: the end isn't after the start on {_some(wrong[LINE].to_list())}")
    return df.select("symbol", "start", "end").cast(MEMBERSHIP_SCHEMA).sort("symbol", "start")  # type: ignore[arg-type]


def _read_actions(path: Path, col: str, kind: str) -> pl.DataFrame:
    df = _symbols(read_table(path, ["date", "symbol", col]), path)
    df = _numbers(_dates(df, "date", path), [col], path)
    bad = df.filter(pl.col(col).is_null() | (pl.col(col) <= 0))
    if bad.height:
        raise CsvError(f"{path}: the {col} must be above 0 on {_some(bad[LINE].to_list())}")
    _once(df, path)
    return df.select(
        "symbol", pl.col("date").alias("ex_date"), pl.lit(kind).alias("kind"), value=col
    )


def _already_adjusted(prices: pl.DataFrame, splits: pl.DataFrame) -> list[str]:
    """Splits that the prices don't show, so the prices were changed for them already."""
    out = []
    for s in splits.iter_rows(named=True):
        size = abs(math.log(s["value"]))
        if size < 0.3:
            continue
        p = prices.filter(pl.col("symbol") == s["symbol"])
        before = p.filter(pl.col("date") < s["ex_date"])["close"].drop_nulls()
        after = p.filter(pl.col("date") >= s["ex_date"])
        now = after["open"].fill_null(after["close"]).drop_nulls()
        if len(before) and len(now) and abs(math.log(before[-1] / now[0])) < size / 2:
            out.append(f"{s['symbol']} {s['ex_date']}")
    return out


def read(files: Files) -> tuple[Dataset, list[str]]:
    prices, notes = read_prices(files.prices)
    first = prices["date"].min()
    assert isinstance(first, date)
    symbols = prices["symbol"].unique().sort().to_list()
    have = set(symbols)

    parts = []
    if files.splits is not None:
        splits = _read_actions(files.splits, "ratio", "split")
        done = _already_adjusted(prices, splits)
        if done:
            raise CsvError(
                f"{files.prices}: the price doesn't move on the day of the split "
                f"({', '.join(done[:5])}), so these prices were already changed for later "
                "splits; use prices as they were traded, or leave out the splits file"
            )
        parts.append(splits)
    if files.dividends is not None:
        parts.append(_read_actions(files.dividends, "amount", "dividend"))
    actions = pl.concat(
        [
            pl.DataFrame(
                schema={
                    "symbol": pl.Utf8,
                    "ex_date": pl.Date,
                    "kind": pl.Utf8,
                    "value": pl.Float64,
                }
            ),
            *parts,
        ]
    )
    unknown = sorted(set(actions["symbol"].to_list()) - have)
    if unknown:
        notes.append(f"splits or dividends for stocks with no prices: {_names(unknown)}")
    actions = actions.filter(pl.col("symbol").is_in(symbols))

    if files.members is not None:
        members = read_members(files.members)
        listed = set(members["symbol"].to_list())
        if not listed & have:
            raise CsvError(f"{files.members}: none of these stocks are in {files.prices}")
        if lost := sorted(listed - have):
            notes.append(
                f"{len(lost)} member(s) have no prices, so they can't trade: {_names(lost)}"
            )
        if extra := sorted(have - listed):
            notes.append(
                f"{len(extra)} stock(s) are never a member, so never bought: {_names(extra)}"
            )
    else:
        members = pl.DataFrame(
            {"symbol": symbols, "start": [first] * len(symbols), "end": [None] * len(symbols)},
            schema=MEMBERSHIP_SCHEMA,
        )
    issues = validate(prices, actions)
    meta = {
        "source": "own files",
        "own": True,
        "symbols": symbols,
        "membership_point_in_time": files.members is not None,
        "issues": [f"{i.symbol} {i.date}: {i.problem}" for i in issues],
    }
    return Dataset(prices, actions, members, meta), notes


def _names(xs: list[str]) -> str:
    return ", ".join(xs[:5]) + (f" and {len(xs) - 5} more" if len(xs) > 5 else "")
