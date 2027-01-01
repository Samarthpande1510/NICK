"""Command line: nk check | explain | run | fmt | data | lsp."""

from __future__ import annotations

import argparse
import json
import math
import sys
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING

from nick import __version__
from nick import ast as A
from nick.avail import Phase
from nick.checker import ProgramResult, check_program
from nick.diagnostics import Diagnostic, Severity, docs_url
from nick.editor import as_dict
from nick.format import FormatError, format_source
from nick.parser import ParseError, parse_all

if TYPE_CHECKING:
    from nick.data.nifty import Dataset
    from nick.engine import Result
    from nick.panel import Panel

DATA = Path("data/nifty50")
MISSING_FILE = "there is no such file"


def _read_source(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None


def _load(path: Path, *, syntax_error: int = 2) -> tuple[str, A.Program | None, int]:
    src = _read_source(path)
    if src is None:
        print(f"{path}: {MISSING_FILE}", file=sys.stderr)
        return "", None, 2
    prog, broken = parse_all(src)
    if not broken:
        return src, prog, 0
    _print_broken(broken, src, path)
    return src, None, syntax_error


def _print_broken(broken: list[Diagnostic], src: str, path: Path) -> None:
    print("\n\n".join(d.render(src, str(path)) for d in broken), file=sys.stderr)
    print(file=sys.stderr)
    print(f"{path}: {len(broken)} error(s)", file=sys.stderr)
    _read_more(broken)


def _read_more(diags: list[Diagnostic]) -> None:
    codes = dict.fromkeys(d.code for d in diags if d.severity is Severity.ERROR)
    for c in list(codes)[:3]:
        print(f"  more about {c.name}: {docs_url(c)}", file=sys.stderr)


def _report(r: ProgramResult, src: str, path: Path) -> None:
    diags = r.all_diagnostics
    if diags:
        print(r.render(src, str(path)), file=sys.stderr)
        print(file=sys.stderr)
    for res in r.results:
        n_err = len(res.errors)
        if res.ok:
            line = f"{path}: {res.strategy.name}: no look-ahead"
            if res.assumptions:
                line += f", given {len(res.assumptions)} stated assumption(s)"
            print(line)
            for a in res.assumptions:
                print(f"  assumes: {a}")
        else:
            print(f"{path}: {res.strategy.name}: {n_err} error(s)", file=sys.stderr)
    n_err, n_warn = len(r.errors), len(diags) - len(r.errors)
    if not r.ok or n_warn:
        out = sys.stdout if r.ok else sys.stderr
        print(f"{path}: {n_err} error(s), {n_warn} warning(s)", file=out)
    _read_more(diags)


def cmd_check_json(files: list[str]) -> int:
    worst = 0
    out = []
    for p in files:
        src = _read_source(Path(p))
        if src is None:
            out.append({"file": p, "ok": False, "error": MISSING_FILE, "diagnostics": []})
            worst = 2
            continue
        prog, broken = parse_all(src)
        if broken or prog is None:
            out.append({"file": p, "ok": False, "diagnostics": [as_dict(d) for d in broken]})
            worst = max(worst, 2)
            continue
        r = check_program(prog)
        out.append(
            {
                "file": p,
                "ok": r.ok,
                "diagnostics": [as_dict(d) for d in r.all_diagnostics],
                "assumptions": r.assumptions,
                "strategies": [
                    {"name": res.strategy.name, "universe": res.strategy.on, "ok": res.ok}
                    for res in r.results
                ],
            }
        )
        if not r.ok:
            worst = max(worst, 1)
    print(json.dumps(out, indent=2))
    return worst


def cmd_check(args: argparse.Namespace) -> int:
    if args.format == "json":
        return cmd_check_json(args.files)
    worst = 0
    for p in args.files:
        src, s, code = _load(Path(p))
        if s is None:
            worst = max(worst, code)
            continue
        r = check_program(s)
        _report(r, src, Path(p))
        if not r.ok:
            worst = max(worst, 1)
    return worst


def cmd_fmt(args: argparse.Namespace) -> int:
    code = 0
    for p in args.files:
        path = Path(p)
        src = sys.stdin.read() if p == "-" else _read_source(path)
        if src is None:
            print(f"{path}: {MISSING_FILE}", file=sys.stderr)
            code = 2
            continue
        try:
            new = format_source(src)
        except ParseError:
            _print_broken(parse_all(src)[1], src, path)
            print(f"{path}: not changed, fix the errors above first", file=sys.stderr)
            code = 2
            continue
        except FormatError as e:
            print(f"{path}: {e}", file=sys.stderr)
            code = 2
            continue
        if p == "-":
            sys.stdout.write(new)
        elif new == src:
            print(f"{path}: already tidy")
        elif args.check:
            print(f"{path}: would change")
            code = max(code, 1)
        else:
            path.write_text(new, encoding="utf-8")
            print(f"{path}: tidied")
    return code


def cmd_lsp(args: argparse.Namespace) -> int:
    from nick.lsp import serve

    return serve()


def cmd_explain(args: argparse.Namespace) -> int:
    path = Path(args.file)
    src, prog, code = _load(path)
    if prog is None:
        return code
    r = check_program(prog)
    for res in r.results:
        s = res.strategy
        uni = s.of_type(A.Universe)
        print(f"strategy {s.name} on {s.on}" + (f" ({uni[0].name})" if uni else ""))
        if res.params:
            print("\nconstants")
            for k, v in res.params.items():
                print(f"  {k} = {v:g}" if isinstance(v, float) else f"  {k} = {v}")
        if res.signal_stamps:
            print("\nsignals (known at)")
            width = max(len(n) for n in res.signal_stamps)
            for sig in s.of_type(A.Signal):
                st = res.signal_stamps.get(sig.name)
                declared = f"   declared @{sig.declared}" if sig.declared is not None else ""
                print(f"  {sig.name:<{width}}  {st}{declared}")
        print("\nrules")
        for info in res.rules:
            ok = "ok " if info.stamp.known_strictly_before(info.event.stamp) else "LEAK"
            what = info.rule.title
            print(
                f"  [{ok}] {what:<15} uses data known at {info.stamp}, trades at {info.event.stamp}"
            )
            print(f"         {A.pretty(info.rule.cond)}")
            if info.rule.limit is not None:
                print(f"         {_limit(info.rule)}")
        if res.assumptions:
            print("\nassumptions")
            for a in res.assumptions:
                print(f"  {a}")
        print()
    _report(r, src, path)
    return 0 if r.ok else 1


def _limit(r: A.Rule) -> str:
    assert r.limit is not None
    wait = ", waiting until that day's close" if r.event.stamp.phase is Phase.OPEN else ""
    return f"only at {A.pretty(r.limit)} or better{wait}"


def _pct(x: float) -> str:
    return "n/a" if math.isnan(x) else f"{x * 100:.1f}%"


def _money(x: float) -> str:
    return f"{x:,.0f}"


def _json_float(x: float) -> float | None:
    return None if math.isnan(x) or math.isinf(x) else float(x)


@dataclass
class _Source:
    ds: Dataset
    panel: Panel
    where: str
    when: str = ""
    notes: list[str] = field(default_factory=list)


def _market_source(chosen: str | None, *, quiet: bool = False) -> _Source:
    from nick.data import nifty

    if chosen is None:
        data = DATA if (DATA / "prices.parquet").exists() else nifty.SAMPLE
    else:
        data = nifty.SAMPLE if chosen == "sample" else Path(chosen)
    if data.suffix.lower() == ".csv":
        raise FileNotFoundError(
            f"`--data` doesn't take a CSV file; name it in the strategy file instead: "
            f"`universe my_stocks {{ prices({data.name}) }}`"
        )
    if not (data / "prices.parquet").exists():
        raise FileNotFoundError(
            f"no data at {data}: run `nk data download` first, or try `--data sample`"
        )
    ds = nifty.load(data)
    market_notes: list[str] = []
    if "Yahoo" in str(ds.meta.get("source")) and ds.meta.get("dividends") != "as paid":
        msg = "warning: old dividends are too small in this download, run `nk data download` again"
        if quiet:
            market_notes.append(msg)
        else:
            print(msg)
    elif "Yahoo" in str(ds.meta.get("source")) and ds.meta.get("prices_from") != "nse":
        msg = "note: prices are Yahoo's, which have mistakes; `nk data nse` takes them from NSE"
        if quiet:
            market_notes.append(msg)
        else:
            print(msg)
    if ds.meta.get("sample"):
        return _Source(
            ds, nifty.to_panel(ds), "NICK's practice prices, all made up", notes=market_notes
        )
    when = f", downloaded {str(ds.meta.get('downloaded_at', '?'))[:10]}"
    return _Source(ds, nifty.to_panel(ds), str(data), when, notes=market_notes)


def _own_source(u: A.Universe, folder: Path) -> _Source:
    from nick.data import nifty, own

    def at(kind: str) -> Path | None:
        name = u.file(kind)
        return folder / name if name else None

    prices = at("prices")
    assert prices is not None
    ds, notes = own.read(own.Files(prices, at("members"), at("splits"), at("dividends")))
    issues = ds.meta["issues"]
    notes += [f"check {i}" for i in issues[:5]]
    if len(issues) > 5:
        notes.append(f"and {len(issues) - 5} more to check: `nk data check {prices}`")
    return _Source(ds, nifty.to_panel(ds), str(prices), notes=notes)


def _run_sources(
    chosen: list[A.Strategy], path: Path, data: str | None, *, quiet: bool
) -> tuple[dict[str, _Source], _Source | None]:
    sources: dict[str, _Source] = {}
    market: _Source | None = None
    for strategy in chosen:
        if strategy.on in sources:
            continue
        uni = strategy.of_type(A.Universe)[0]
        if uni.files:
            sources[strategy.on] = _own_source(uni, path.parent)
        else:
            market = market or _market_source(data, quiet=quiet)
            sources[strategy.on] = market
    return sources, market


def _run_backtest(
    strategy: A.Strategy, source: _Source, capital: float, start: date | None, end: date | None
) -> Result | str:
    from nick.engine import Backtest
    from nick.evaluator import EvalError

    try:
        out = Backtest(strategy, source.panel, capital=capital, start=start, end=end).run()
    except EvalError as exc:
        return str(exc)
    return out if out.dates else "no trading days in the chosen period"


def _missing_data_notes(strategy: A.Strategy, source: _Source) -> list[str]:
    return [
        f"`{d.name}` is empty: NICK has no numbers for {d.source} yet, it only checks their timing"
        for d in strategy.of_type(A.Data)
        if d.source not in source.panel.filings
    ]


def _result_notes(out: Result, source: _Source) -> list[str]:
    notes = list(out.notes)
    known = _membership_known_until(source.ds)
    if known is not None and out.dates[-1] > known:
        notes.append(
            f"the membership history only goes up to {known}; after that the index is assumed "
            "unchanged, so later joins and exits are missing"
        )
    if source.ds.meta.get("sample"):
        notes.append("made-up prices, so this says nothing about real markets")
    return notes


def cmd_run_json(args: argparse.Namespace, start: date | None, end: date | None) -> int:
    path = Path(args.file)
    src = _read_source(path)
    if src is None:
        error = {"file": args.file, "ok": False, "error": MISSING_FILE, "strategies": []}
        print(json.dumps(error, indent=2))
        return 2

    from nick.data.own import CsvError

    prog, broken = parse_all(src)
    if broken or prog is None:
        print(
            json.dumps(
                {
                    "file": args.file,
                    "ok": False,
                    "diagnostics": [as_dict(d) for d in broken],
                    "strategies": [],
                },
                indent=2,
            )
        )
        return 1
    r = check_program(prog)
    if not r.ok:
        print(
            json.dumps(
                {
                    "file": args.file,
                    "ok": False,
                    "diagnostics": [as_dict(d) for d in r.all_diagnostics],
                    "strategies": [],
                },
                indent=2,
            )
        )
        return 1
    chosen = [x.strategy for x in r.results if args.strategy in (None, x.strategy.name)]
    if not chosen:
        print(
            json.dumps(
                {
                    "file": args.file,
                    "ok": False,
                    "error": f"there is no strategy named {args.strategy} in {path}",
                    "strategies": [],
                },
                indent=2,
            )
        )
        return 1
    try:
        sources, market = _run_sources(chosen, path, args.data, quiet=True)
    except (CsvError, OSError) as e:
        print(
            json.dumps(
                {"file": args.file, "ok": False, "error": str(e), "strategies": []},
                indent=2,
            )
        )
        return 2

    code = 0
    strategies: list[dict[str, object]] = []
    for res in r.results:
        s = res.strategy
        if args.strategy and s.name != args.strategy:
            continue
        source = sources[s.on]
        out = _run_backtest(s, source, args.capital, start, end)
        if isinstance(out, str):
            strategies.append({"name": s.name, "universe": s.on, "ok": False, "error": out})
            code = 1
            continue
        if out.conflicts:
            strategies.append(
                {
                    "name": s.name,
                    "universe": s.on,
                    "ok": False,
                    "error": (
                        f"entry and exit both fired on the same day ({len(out.conflicts)} times)"
                    ),
                    "conflicts": [
                        {"date": c.day.isoformat(), "symbol": c.symbol} for c in out.conflicts
                    ],
                }
            )
            code = 1
            continue
        m = out.metrics()
        notes = list(source.notes)
        if args.data is not None and market is None:
            notes.append("`--data` isn't used here, because the universe names its own files")
        notes.extend(_missing_data_notes(s, source))
        notes.extend(_result_notes(out, source))
        folder = Path(args.out) / s.name
        _save(out, folder)
        results: dict[str, float | int | None] = {
            "final_value": _json_float(float(out.equity[-1])),
            "total_return": _json_float(m["total_return"]) if "total_return" in m else None,
            "cagr": _json_float(m["cagr"]) if "cagr" in m else None,
            "volatility": _json_float(m["volatility"]) if "volatility" in m else None,
            "sharpe": _json_float(m["sharpe"]) if "sharpe" in m else None,
            "max_drawdown": _json_float(m["max_drawdown"]) if "max_drawdown" in m else None,
            "trades": int(m["trades"]) if "trades" in m else 0,
            "win_rate": _json_float(m["win_rate"]) if "win_rate" in m else None,
            "costs_paid": _json_float(m["costs_paid"]) if "costs_paid" in m else 0.0,
            "interest": _json_float(out.interest),
            "short_fees": _json_float(out.borrow_paid),
        }
        strategies.append(
            {
                "name": s.name,
                "universe": s.on,
                "ok": True,
                "period": {
                    "start": out.dates[0].isoformat(),
                    "end": out.dates[-1].isoformat(),
                    "days": len(out.dates),
                },
                "capital": float(args.capital),
                "results": results,
                "assumptions": list(res.assumptions),
                "notes": notes,
                "saved": {
                    "equity": str(folder / "equity.csv"),
                    "trades": str(folder / "trades.csv"),
                },
            }
        )
    print(
        json.dumps(
            {"file": args.file, "ok": code == 0, "strategies": strategies},
            indent=2,
            allow_nan=False,
        )
    )
    return code


def _run_date(option: str, value: str | None) -> date | None:
    if value is None:
        return None
    try:
        day = date.fromisoformat(value)
    except ValueError:
        pass
    else:
        if day.isoformat() == value:
            return day
    raise ValueError(f"{option}: invalid date {value!r}, use YYYY-MM-DD (e.g. 2024-01-31)")


def cmd_run(args: argparse.Namespace) -> int:
    try:
        start = _run_date("--start", args.start)
        end = _run_date("--end", args.end)
    except ValueError as e:
        if args.format == "json":
            print(json.dumps({"file": args.file, "ok": False, "error": str(e), "strategies": []}))
        else:
            print(f"not run: {e}")
        return 2

    if args.format == "json":
        return cmd_run_json(args, start, end)

    path = Path(args.file)
    src, prog, code = _load(path, syntax_error=1)
    if prog is None:
        return code

    from nick.data.own import CsvError

    r = check_program(prog)
    if not r.ok:
        _report(r, src, path)
        print("not run: fix the errors above first")
        return 1
    chosen = [x.strategy for x in r.results if args.strategy in (None, x.strategy.name)]
    if not chosen:
        print(f"there is no strategy named {args.strategy} in {path}")
        return 1
    try:
        sources, market = _run_sources(chosen, path, args.data, quiet=False)
    except (CsvError, OSError) as e:
        print(f"not run: {e}")
        return 2
    if args.data is not None and market is None:
        print("note: `--data` isn't used here, because the universe names its own files")
    sample = market is not None and bool(market.ds.meta.get("sample"))
    code = 0
    for res in r.results:
        s = res.strategy
        if args.strategy and s.name != args.strategy:
            continue
        source = sources[s.on]
        panel = source.panel
        print(f"strategy {s.name} on {s.on} ({s.of_type(A.Universe)[0].name})")
        stocks = "1 stock" if panel.S == 1 else f"{panel.S} stocks"
        print(
            f"  data         {source.where}: {stocks}, "
            f"{panel.dates[0]} to {panel.dates[-1]}{source.when}"
        )
        for n in source.notes:
            print(f"  note         {n}")
        out = _run_backtest(s, source, args.capital, start, end)
        if isinstance(out, str):
            print(f"  not run: {out}")
            code = 1
            continue
        print(f"  period       {out.dates[0]} to {out.dates[-1]} ({len(out.dates)} trading days)")
        print(f"  capital      {_money(args.capital)}")
        for info in res.rules:
            what = info.rule.title
            print(
                f"  timing       {what}: data known at {info.stamp}, trades at {info.event.stamp}"
            )
            if info.rule.limit is not None:
                print(f"  limit        {what}: {_limit(info.rule)}")
        for n in _missing_data_notes(s, source):
            print(f"  note         {n}")
        for c in s.of_type(A.Cost):
            side = "" if c.side == "both" else f" on {c.side}"
            print(f"  cost         {c.name} {c.fraction * 100:g}%{side}")
        for i in s.of_type(A.Impact):
            print(f"  cost         impact {i.fraction * 100:g}% at {i.at * 100:g}% of volume")
        for f in s.of_type(A.FillLimit):
            print(f"  fills        at most {f.fraction * 100:g}% of usual daily volume")
        for earns in s.of_type(A.Interest):
            print(f"  interest     {earns.rate * 100:g}% a year on idle cash")
        for b in s.of_type(A.ShortCosts):
            print(f"  shorts       cost {b.rate * 100:g}% a year")
        for x in s.of_type(A.Delisting):
            print(f"  delisting    loses {x.loss * 100:g}% when the payout isn't known")
        for a in res.assumptions:
            print(f"  assumption   {a}")
        if out.conflicts:
            first = ", ".join(f"{c.day} {c.symbol}" for c in out.conflicts[:10])
            more = f", and {len(out.conflicts) - 10} more" if len(out.conflicts) > 10 else ""
            print(
                f"error[NICK-E301]: entry and exit both fired on the same day "
                f"({len(out.conflicts)} times)\n  {first}{more}\n"
                "  help: add `on_conflict_exit` or `on_conflict_entry` to the entry line to say which one wins"
            )
            code = 1
            continue
        m = out.metrics()
        print("  results")
        print(f"    final value    {_money(out.equity[-1])}")
        print(f"    total return   {_pct(m['total_return'])}")
        print(f"    per year       {_pct(m['cagr'])}")
        print(f"    volatility     {_pct(m['volatility'])} a year")
        print(f"    sharpe         {m['sharpe']:.2f}")
        print(f"    max drawdown   {_pct(m['max_drawdown'])}")
        print(f"    trades         {int(m['trades'])} (won {_pct(m['win_rate'])})")
        print(f"    costs paid     {_money(m['costs_paid'])}")
        if out.interest:
            print(f"    interest       {_money(out.interest)}")
        if out.borrow_paid:
            print(f"    short fees     {_money(out.borrow_paid)}")
        for n in _result_notes(out, source):
            print(f"  note         {n}")
        folder = Path(args.out) / s.name
        _save(out, folder)
        print(f"  saved        {folder}/equity.csv, {folder}/trades.csv")
        print()
    if sample:
        print("for real prices, run `nk data download --start 2010-01-01` and then `nk data nse`")
    return code


def _membership_known_until(ds: object) -> date | None:
    m = getattr(ds, "membership", None)
    if m is None or m.is_empty() or getattr(ds, "meta", {}).get("own"):
        return None
    until = getattr(ds, "meta", {}).get("membership_until")
    if until:
        return date.fromisoformat(until)
    dates = m["start"].to_list() + [d for d in m["end"].to_list() if d is not None]
    if not dates:
        return None
    from nick.data import nifty

    builtin = nifty.read_membership()
    b = builtin["start"].to_list() + [d for d in builtin["end"].to_list() if d is not None]
    last: date = max(dates)
    if last == nifty.FIRST_BUILTIN_LAST_CHANGE:
        return nifty.FIRST_BUILTIN_UNTIL
    return nifty.BUILTIN_MEMBERSHIP_UNTIL if last == max(b) else last


def _save(out: object, folder: Path) -> None:
    import polars as pl

    from nick.engine import Result

    assert isinstance(out, Result)
    folder.mkdir(parents=True, exist_ok=True)
    pl.DataFrame({"date": out.dates, "equity": out.equity}).write_csv(folder / "equity.csv")
    pl.DataFrame(
        [
            {
                "symbol": t.symbol,
                "side": t.side,
                "entry_date": t.entry_date,
                "entry_price": t.entry_price,
                "exit_date": t.exit_date,
                "exit_price": t.exit_price,
                "shares": int(t.shares),
                "return": t.pnl,
            }
            for t in out.trades
        ],
        schema={
            "symbol": pl.String,
            "side": pl.String,
            "entry_date": pl.Date,
            "entry_price": pl.Float64,
            "exit_date": pl.Date,
            "exit_price": pl.Float64,
            "shares": pl.Int64,
            "return": pl.Float64,
        },
    ).write_csv(folder / "trades.csv")


def cmd_data_download(args: argparse.Namespace) -> int:
    import polars as pl

    from nick.data import nifty

    today = args.symbols.split(",") if args.symbols else nifty.fetch_constituents()
    changes = pl.read_csv(args.changes, try_parse_dates=True) if args.changes else None
    membership = None
    if changes is None and not args.today_only:
        membership = nifty.read_membership(Path(args.membership) if args.membership else None)
        new, gone = nifty.compare_with_today(membership, today)
        if new or gone:
            print("membership history is behind today's index list:")
            if new:
                print(f"  in the index today but not in the history: {', '.join(new)}")
            if gone:
                print(f"  in the history but not in the index today: {', '.join(gone)}")
            print("  add the dates of these changes to the membership file to fix this")
    ds = nifty.download(
        today, date.fromisoformat(args.start), changes=changes, membership=membership
    )
    if membership is not None and not args.membership:
        ds.meta["membership_until"] = nifty.BUILTIN_MEMBERSHIP_UNTIL.isoformat()
    issues = nifty.validate(ds.prices, ds.actions) if not ds.prices.is_empty() else []
    ds.meta["issues"] = [f"{i.symbol} {i.date}: {i.problem}" for i in issues]
    nifty.save(ds, Path(args.out))
    n_sym = ds.prices["symbol"].n_unique() if ds.prices.height else 0
    print(f"saved {ds.prices.height} rows for {n_sym} symbols to {args.out}")
    print(
        f"{ds.actions.height} corporate actions, {len(issues)} data issue(s), "
        f"{len(ds.meta['failed'])} failed download(s)"
    )
    for f in ds.meta["failed"]:
        print(f"  no prices: {f}")
    print("next, run `nk data nse` to take the prices from NSE's own files")
    if not ds.point_in_time_membership:
        print(
            "membership: today's list only (strategies must use `allow survivorship` until history is added)"
        )
    return 0


def cmd_data_nse(args: argparse.Namespace) -> int:
    from nick.data import nifty, nse

    folder = Path(args.path)
    ds = nifty.load(folder)
    if ds.meta.get("prices_from") == "nse":
        print("this data already has NSE's prices")
        print("  for newer days, run `nk data download` and then `nk data nse` again")
        return 0
    if ds.meta.get("dividends") != "as paid":
        print("this download is from an older NICK: run `nk data download` again first")
        return 1
    print("reading NSE's daily files (5 to 25 minutes the first time, then they are kept)")
    try:
        new = nse.replace_prices(ds, Path(args.cache))
    except OSError as e:
        print(f"error: NSE stopped answering ({e})")
        print("  the days already downloaded are kept; run the same command again to continue")
        return 1
    nifty.save(new, folder)
    n = new.actions["kind"].value_counts()
    count = dict(zip(n["kind"].to_list(), n["count"].to_list(), strict=True))
    print(
        f"saved {new.prices.height} rows for {new.prices['symbol'].n_unique()} stocks, "
        "all prices from NSE"
    )
    print(
        f"  {count.get('split', 0)} splits and bonuses, {count.get('demerger', 0)} demergers, "
        f"{count.get('rights', 0)} rights issues, {count.get('dividend', 0)} dividends"
    )
    for f in new.meta["failed"]:
        print(f"  no prices: {f}")
    for i in new.meta["issues"]:
        print(f"  check: {i}")
    return 0


def cmd_data_check(args: argparse.Namespace) -> int:
    from nick.data import nifty, own

    path = Path(args.path)
    mine = path.suffix.lower() == ".csv" or (path.is_dir() and not (path / "meta.json").exists())
    if mine:
        try:
            ds, notes = own.read(own.Files(path))
        except (own.CsvError, OSError) as e:
            print(f"error: {e}")
            return 2
        for n in notes:
            print(f"note: {n}")
    else:
        ds = nifty.load(path)
    issues = nifty.validate(ds.prices, ds.actions)
    print(
        f"{ds.prices.height} rows, {ds.prices['symbol'].n_unique()} symbols, "
        f"{ds.prices['date'].min()!s} to {ds.prices['date'].max()!s}"
    )
    if not mine:
        print(
            f"downloaded {ds.meta.get('downloaded_at')}, "
            f"point-in-time membership: {ds.point_in_time_membership}"
        )
    for i in issues[:50]:
        print(f"  {i.symbol} {i.date}: {i.problem}")
    if len(issues) > 50:
        print(f"  ... and {len(issues) - 50} more")
    return 0 if not issues else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="nk", description="NICK: No Information from Coming Knowledge"
    )
    ap.add_argument("--version", action="version", version=f"nk {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("check", help="type-check strategies for look-ahead")
    c.add_argument("files", nargs="+")
    c.add_argument("--format", choices=["text", "json"], default="text")
    c.set_defaults(fn=cmd_check)

    e = sub.add_parser("explain", help="show when every signal is known and when every rule trades")
    e.add_argument("file")
    e.set_defaults(fn=cmd_explain)

    r = sub.add_parser("run", help="check a strategy and backtest it")
    r.add_argument("file")
    r.add_argument(
        "--data",
        help="dataset folder, or `sample` for made-up practice prices "
        f"(default: {DATA}, or the sample if you haven't downloaded any)",
    )
    r.add_argument("--strategy", help="run only this strategy from the file")
    r.add_argument("--start", help="first trading day, YYYY-MM-DD")
    r.add_argument("--end", help="last trading day, YYYY-MM-DD")
    r.add_argument("--capital", type=float, default=1_000_000.0)
    r.add_argument("--out", default="results", help="where to save equity and trades")
    r.add_argument("--format", choices=["text", "json"], default="text")
    r.set_defaults(fn=cmd_run)

    f = sub.add_parser("fmt", help="tidy the layout of strategy files")
    f.add_argument("files", nargs="+", help="files to tidy, or - to read from another program")
    f.add_argument("--check", action="store_true", help="only say what would change")
    f.set_defaults(fn=cmd_fmt)

    ls = sub.add_parser("lsp", help="run the language server (your editor starts this)")
    ls.add_argument("--stdio", action="store_true", help="accepted, because some editors add it")
    ls.set_defaults(fn=cmd_lsp)

    d = sub.add_parser("data", help="download and inspect market data")
    dsub = d.add_subparsers(dest="data_cmd", required=True)
    dl = dsub.add_parser("download", help="download NIFTY 50 daily data")
    dl.add_argument("--out", default=str(DATA))
    dl.add_argument("--start", default="2010-01-01")
    dl.add_argument("--symbols", help="comma-separated, default: current NIFTY 50")
    dl.add_argument(
        "--membership",
        help="CSV of membership intervals (symbol,start,end); default: the built-in NIFTY 50 history",
    )
    dl.add_argument(
        "--changes", help="CSV of index changes (date,added,removed) instead of --membership"
    )
    dl.add_argument(
        "--today-only",
        action="store_true",
        help="use today's members for every date (survivorship bias)",
    )
    dl.set_defaults(fn=cmd_data_download)
    dn = dsub.add_parser("nse", help="take every price from NSE's own daily files")
    dn.add_argument("path", nargs="?", default=str(DATA))
    dn.add_argument("--cache", default="data/nse_cache", help="where to keep the daily files")
    dn.set_defaults(fn=cmd_data_nse)
    dc = dsub.add_parser("check", help="look for odd prices in a download or in your own CSV")
    dc.add_argument("path", nargs="?", default=str(DATA))
    dc.set_defaults(fn=cmd_data_check)

    args = ap.parse_args(argv)
    return int(args.fn(args))


if __name__ == "__main__":
    sys.exit(main())
