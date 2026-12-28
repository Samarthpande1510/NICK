"""Test 9: follow three strategies live, with pretend money.

Run each evening: python benchmarks/test9_paper.py --home data/paper_test
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import re
import sys
import urllib.error
import zipfile
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

import nick
from nick import ast as A
from nick.data import nse
from nick.data.actions import work_out
from nick.data.nifty import EVENT_SCHEMA, Dataset, _actions_frame, read_events, to_panel
from nick.data.nifty import read_membership as built_in_members
from nick.engine import Backtest
from nick.panel import Panel
from nick.parser import parse

HERE = Path(__file__).resolve().parent
NAMES = ("trend", "breakout", "dip")
FIRST = date(2026, 12, 31)
CAPITAL = 1_000_000.0
WARM_UP = timedelta(days=370)
IST = timezone(timedelta(hours=5, minutes=30))
OPEN = time(9, 0)
SITE = "https://nsearchives.nseindia.com"
INDICES = ("Nifty 50", "NIFTY50 Equal Weight")

Fetch = Callable[[str], bytes]


def get(url: str, fetch: Fetch = nse.fetch) -> bytes | None:
    for i in range(3):
        try:
            return fetch(url)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            if i == 2:
                raise
        except OSError:
            if i == 2:
                raise
    return None


def kept(path: Path, make: Callable[[], bytes | None]) -> bytes | None:
    if path.exists():
        return path.read_bytes()
    raw = make()
    if raw is not None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
    return raw


def coming_actions(home: Path, d: date) -> list[dict[str, str]]:
    """NSE's list of splits, dividends and so on, as it stood on the evening of day d."""

    def make() -> bytes | None:
        raw = get(f"{SITE}/archives/equities/bhavcopy/pr/PR{d:%d%m%y}.zip")
        if raw is None:
            return None
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            return z.read(next(n for n in z.namelist() if n.lower().startswith("bc")))

    raw = kept(home / "actions" / f"{d}.csv", make)
    if raw is None:
        raise SystemExit(f"NSE's list of dividends and splits for {d} isn't out yet")
    lines = csv.DictReader(io.StringIO(raw.decode("latin-1")))
    rows = [{k.strip(): (v or "").strip() for k, v in r.items() if k} for r in lines]
    # other series of the same stock can show another ex-date
    best: dict[str, int] = {}
    for r in rows:
        if r["SERIES"] in nse.SERIES:
            rank = nse.SERIES.index(r["SERIES"])
            best[r["SYMBOL"]] = min(best.get(r["SYMBOL"], rank), rank)
    return [
        r
        for r in rows
        if r["SERIES"] in nse.SERIES and nse.SERIES.index(r["SERIES"]) == best[r["SYMBOL"]]
    ]


NUM = r"(\d+(?:\.\d+)?|\.\d+)"
SPLIT = re.compile(rf"SPLI?T.*?{NUM}.*?TO\D*?{NUM}")
BONUS = re.compile(r"BONUS\D*(\d+)\s*:\s*(\d+)")
IGNORE = re.compile(r"^(?:ANNUAL GENERAL|EXTRA ?ORDINARY GENERAL|AGM|EGM|BUY ?BACK|INTEREST)")


def read_purpose(text: str) -> tuple[list[tuple[str, float | None, float | None]], bool]:
    """(kind, ratio, cash) for each part, and whether everything was understood."""
    t = text.upper()
    out: list[tuple[str, float | None, float | None]] = []
    if m := SPLIT.search(t):
        out.append(("split", float(m[1]) / float(m[2]), None))
        t = t.replace(m[0], " ")
    if m := BONUS.search(t):
        out.append(("bonus", 1 + int(m[1]) / int(m[2]), None))
        t = t.replace(m[0], " ")
    if "RIGHT" in t or "RGHT" in t:
        return out, False  # the full issue price isn't in the list, so it goes in extra.csv
    if "DEMERGER" in t:
        out.append(("demerger", None, None))
    if "DIV" in t or "DV" in t:
        paid = [float(x) for x in re.findall(NUM, t)]
        if not paid:
            return out, False
        out.append(("dividend", None, sum(paid)))
    return out, bool(out) or bool(IGNORE.match(t))


def read_date(text: str) -> date:
    return datetime.strptime(text, "%d/%m/%Y" if "/" in text else "%Y-%m-%d").date()


def events(
    lists: dict[date, list[dict[str, str]]],
    symbols: set[str],
    until: date,
    extra: Path | None = None,
) -> tuple[pl.DataFrame, list[str]]:
    """For each ex-date, the last list published by that day counts."""
    days = sorted(lists)
    rows, problems = [], []
    for n, d in enumerate(days):
        upto = days[n + 1] - timedelta(days=1) if n + 1 < len(days) else until
        seen = set()
        for r in lists[d]:
            sym = nse.FORMER.get(r["SYMBOL"], r["SYMBOL"])
            key = (sym, r["EX_DT"], r["PURPOSE"])
            if sym not in symbols or key in seen or not r["EX_DT"]:
                continue
            seen.add(key)
            ex = read_date(r["EX_DT"])
            if not d <= ex <= upto:
                continue
            parts, clear = read_purpose(r["PURPOSE"])
            if not clear:
                problems.append(f"{sym} {ex}: can't read '{r['PURPOSE']}'")
            rows += [
                {"symbol": sym, "date": ex, "kind": k, "into": None, "ratio": q, "cash": c}
                for k, q, c in parts
            ]
    paid: dict[tuple[str, date], float] = {}
    for r in rows:
        if r["kind"] == "dividend":
            paid[r["symbol"], r["date"]] = paid.get((r["symbol"], r["date"]), 0.0) + r["cash"]
    rows = [r for r in rows if r["kind"] != "dividend"] + [
        {"symbol": s, "date": d, "kind": "dividend", "into": None, "ratio": None, "cash": c}
        for (s, d), c in paid.items()
    ]
    if extra is not None and extra.exists():
        rows += read_events(extra).to_dicts()
    ours = {(r["symbol"], r["date"]) for r in rows}
    known = read_events().filter(pl.col("symbol").is_in(list(symbols)))
    rows += [r for r in known.to_dicts() if (r["symbol"], r["date"]) not in ours]
    return pl.DataFrame(rows, schema=EVENT_SCHEMA), problems


def members_on(home: Path, d: date, today: date) -> list[str]:
    """The index as NSE listed it that evening, or on the last evening we have a list for."""
    if d == today:
        url = f"{SITE}/content/indices/ind_nifty50list.csv"
        if kept(home / "members" / f"{d}.csv", lambda: get(url)) is None:
            raise SystemExit("NSE's list of index members didn't download")
    lists = [f for f in sorted((home / "members").glob("*.csv")) if f.stem <= str(d)]
    if not lists:
        m = built_in_members()
        on = (pl.col("start") <= d) & (pl.col("end").is_null() | (pl.col("end") > d))
        return sorted(m.filter(on)["symbol"].to_list())
    rows = csv.DictReader(io.StringIO(lists[-1].read_text(encoding="utf-8-sig")))
    return sorted(nse.FORMER.get(r["Symbol"], r["Symbol"]) for r in rows)


def index_closes(home: Path, d: date) -> dict[str, float]:
    url = f"{SITE}/content/indices/ind_close_all_{d:%d%m%Y}.csv"
    raw = kept(home / "indices" / f"{d}.csv", lambda: get(url)) or b""
    rows = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
    want = {n.lower(): n for n in INDICES}
    return {
        want[r["Index Name"].lower()]: float(r["Closing Index Value"])
        for r in rows
        if r["Index Name"].lower() in want
    }


class Market:
    def __init__(self, home: Path, first: date, last: date, today: date) -> None:
        self.home, self.first = home, first
        start = first - WARM_UP
        days = [start + timedelta(days=i) for i in range((last - start).days + 1)]
        m = built_in_members()
        old = set(m.filter(pl.col("end").is_null() | (pl.col("end") > start))["symbol"].to_list())
        self.today = today
        live = {s for d in days if d >= first for s in members_on(home, d, today)}
        self.symbols = old | live
        self.prices = nse.prices(sorted(self.symbols), days, home / "prices", progress=False)
        self.days = sorted(self.prices["date"].unique().to_list())
        with ThreadPoolExecutor(4) as pool:
            lists = pool.map(lambda d: coming_actions(home, d), self.days)
            self.lists = dict(zip(self.days, lists, strict=True))

    def panel(self, d: date) -> tuple[Panel, list[str]]:
        """What was known on the evening of day d, plus an empty next day to plan for."""
        px = self.prices.filter(pl.col("date") <= d)
        tomorrow = d + timedelta(days=3 if d.weekday() == 4 else 1)
        lists = {k: v for k, v in self.lists.items() if k <= d}
        ev, problems = events(lists, self.symbols, tomorrow, self.home / "extra.csv")
        now = px.filter(pl.col("date") == d)
        for e in ev.filter(pl.col("date") == tomorrow).iter_rows(named=True):
            hit = pl.col("symbol") == e["symbol"]
            if e["kind"] in ("split", "bonus"):
                change = [
                    pl.when(hit).then(pl.col(c) / e["ratio"]).otherwise(pl.col(c)).alias(c)
                    for c in ("open", "high", "low", "close")
                ]
            elif e["kind"] == "dividend":
                change = [
                    pl.when(hit)
                    .then(pl.col("close") - e["cash"])
                    .otherwise(pl.col("close"))
                    .alias("close")
                ]
            else:
                continue
            now = now.with_columns(change)
        guess = now.with_columns(
            pl.lit(tomorrow).alias("date"),
            *(pl.col("close").alias(c) for c in ("open", "high", "low")),
        )
        px = pl.concat([px, guess]).sort("symbol", "date")
        none = _actions_frame([])
        acts, more = work_out(px, px.clear(), none, ev)
        p = to_panel(Dataset(px, _actions_frame(acts), built_in_members(), {}))
        col = {s: j for j, s in enumerate(p.symbols)}
        names: list[str] = []
        for i, day in enumerate(p.dates):
            if day < self.first:
                continue
            if day <= d:
                names = members_on(self.home, day, self.today)
            p.member[i] = False
            p.member[i, [col[s] for s in names if s in col]] = True
        problems += [
            f"{s}: in the index but no price today"
            for s in names
            if s not in set(now["symbol"].to_list())
        ]
        return p, problems + more


def follow(program: A.Program, p: Panel, first: date) -> dict[str, Any]:
    """Run up to today, then one day more to get tomorrow's orders from the engine itself."""
    today, tomorrow = p.dates[-2], p.dates[-1]
    s = program.strategies[0]
    bt = Backtest(s, p, capital=CAPITAL, start=first, end=today)
    res = bt.run()
    ahead = Backtest(s, p, capital=CAPITAL, start=first).run()
    fills = [
        {"date": str(d), "side": side, "symbol": t.symbol, "shares": t.shares, "price": px}
        for t in res.trades
        for d, side, px in (
            (t.entry_date, "buy", t.entry_price),
            (t.exit_date, "sell", t.exit_price),
        )
        if d is not None
    ]
    return {
        "value": round(float(res.equity[-1]), 2),
        "cash": round(bt.cash, 2),
        "holds": {p.symbols[j]: x.shares for j, x in sorted(bt.pos.items())},
        "fills": sorted(fills, key=lambda f: (f["date"], f["side"], f["symbol"])),
        "values": {str(d): round(float(v), 2) for d, v in zip(res.dates, res.equity, strict=True)},
        "plan": {
            "sell": sorted(t.symbol for t in ahead.trades if t.exit_date == tomorrow),
            "buy": {
                t.symbol: t.shares
                for t in sorted(ahead.trades, key=lambda t: t.symbol)
                if t.entry_date == tomorrow
            },
        },
        "notes": res.notes + [f"{c.day} {c.symbol}: buy and sell" for c in res.conflicts],
    }


def compare(before: dict[str, Any], now: dict[str, Any], day: str) -> list[str]:
    """What the last record planned and valued, against what today's run says happened."""
    out = []
    done = [f for f in now["fills"] if f["date"] == day]
    for side in ("sell", "buy"):
        plan, real = set(before["plan"][side]), {f["symbol"] for f in done if f["side"] == side}
        out += [f"planned to {side} {s}, but it didn't happen" for s in sorted(plan - real)]
        out += [f"{side} {s} wasn't planned" for s in sorted(real - plan)]
    for d, v in before["values"].items():
        if now["values"].get(d) != v:
            out.append(f"the value on {d} was {v} and is now {now['values'].get(d)}")
    if [f for f in now["fills"] if f["date"] < day] != before["fills"]:
        out.append("earlier trades changed")
    return out


def record(home: Path, market: Market, d: date, made: datetime) -> dict[str, Any]:
    p, problems = market.panel(d)
    log = home / "log"
    earlier = sorted(log.glob("*.json"))
    last = json.loads(earlier[-1].read_text()) if earlier else None
    following = [x for x in market.days if x > d]
    due = datetime.combine(following[0] if following else p.dates[-1], OPEN, IST)
    programs = {n: (HERE / "paper" / f"{n}.nick").read_text() for n in NAMES}
    out: dict[str, Any] = {
        "date": str(d),
        "made": made.isoformat(timespec="seconds"),
        "on_time": made < due,
        "nick": nick.__version__,
        "rules": {n: hashlib.sha256(t.encode()).hexdigest() for n, t in programs.items()},
        "before": hashlib.sha256(earlier[-1].read_bytes()).hexdigest() if earlier else None,
        "index": index_closes(home, d),
        "problems": [
            x
            for x in problems
            if x.split(":")[0].split()[-1] >= str(market.first) or "no price" in x
        ],
        "strategies": {},
    }
    for n, text in programs.items():
        now = follow(parse(text), p, market.first)
        now["differences"] = compare(last["strategies"][n], now, str(d)) if last else []
        out["strategies"][n] = now
    if not out["index"]:
        out["problems"].append("no index values for the day")
    if last and last["rules"] != out["rules"]:
        out["problems"].append("a strategy file changed since the last record")
    log.mkdir(parents=True, exist_ok=True)
    text = json.dumps(out, indent=1) + "\n"
    with open(log / f"{d}.json", "x") as f:
        f.write(text)
    with open(home / "hashes.txt", "a") as f:
        print(d, hashlib.sha256(text.encode()).hexdigest(), file=f)
    return out


def publish(home: Path, folder: Path) -> None:
    """The public part of every record: stock names and our own results, no NSE prices."""
    orders, checks = [], []
    for f in sorted((home / "log").glob("*.json")):
        r = json.loads(f.read_text())
        sha = hashlib.sha256(f.read_bytes()).hexdigest()
        for n, s in r["strategies"].items():
            on_time = "yes" if r["on_time"] else "no"
            sell, buy = " ".join(s["plan"]["sell"]), " ".join(s["plan"]["buy"])
            orders.append([r["date"], r["made"], on_time, n, sell, buy, sha])
            if r["before"]:
                as_planned = "no" if s["differences"] else "yes"
                why = "; ".join(s["differences"])
                checks.append([r["date"], n, round(s["value"]), len(s["holds"]), as_planned, why])
    folder.mkdir(parents=True, exist_ok=True)
    for name, head, rows in (
        ("orders", ["evening", "written", "on_time", "strategy", "sell", "buy", "sha256"], orders),
        ("checks", ["date", "strategy", "value", "stocks", "as_planned", "differences"], checks),
    ):
        with open(folder / f"{name}.csv", "w", newline="") as out:
            csv.writer(out, lineterminator="\n").writerows([head, *rows])


def show(r: dict[str, Any]) -> None:
    print(f"\n{r['date']}{'' if r['on_time'] else '  (late, so its plan does not count)'}")
    for n, s in r["strategies"].items():
        buy = ", ".join(f"{k} ({v:.0f})" for k, v in s["plan"]["buy"].items()) or "nothing"
        sell = ", ".join(s["plan"]["sell"]) or "nothing"
        print(f"  {n:<9} {s['value']:>12,.0f}  holds {len(s['holds'])}  buy {buy}  sell {sell}")
        for x in s["differences"]:
            print(f"    DIFFERENT: {x}")
    for x in r["problems"]:
        print(f"  check: {x}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--home", type=Path, default=Path("data/paper_test"))
    ap.add_argument("--first", type=date.fromisoformat, default=FIRST, help="first evening")
    ap.add_argument("--until", type=date.fromisoformat, help="last evening, for a trial")
    ap.add_argument("--public", type=Path, help="folder for the part that can be published")
    a = ap.parse_args()
    made = datetime.now(UTC).astimezone(IST)
    today = made.date()
    last = min(a.until or today, today)
    if last < a.first:
        print(f"the test starts on {a.first}")
        return 0
    if last == today:
        members_on(a.home, today, today)
    market = Market(a.home, a.first, last, today)
    todo = [d for d in market.days if d >= a.first and not (a.home / "log" / f"{d}.json").exists()]
    for d in todo:
        show(record(a.home, market, d, made))
    if not todo:
        print("nothing new: NSE hasn't put out a file since the last record")
    if a.public:
        publish(a.home, a.public)
    return 0


if __name__ == "__main__":
    np.seterr(all="ignore")
    sys.exit(main())
