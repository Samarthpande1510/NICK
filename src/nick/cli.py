"""Command line: nk check | explain | run | data."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

from nick import __version__
from nick import ast as A
from nick.checker import ProgramResult, check_program
from nick.diagnostics import Diagnostic
from nick.parser import ParseError, parse


def _load(path: Path) -> tuple[str, A.Program | None, int]:
    src = path.read_text(encoding="utf-8")
    try:
        return src, parse(src), 0
    except ParseError as e:
        print(e.diagnostic.render(src, str(path)), file=sys.stderr)
        return src, None, 2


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


def _as_dict(d: Diagnostic) -> dict[str, object]:
    return {
        "code": f"NICK-{d.code.name}",
        "severity": d.severity.value,
        "message": d.message,
        "line": d.span.line,
        "col": d.span.col,
        "end_line": d.span.end_line,
        "end_col": d.span.end_col,
        "label": d.label,
        "notes": list(d.notes),
        "help": d.help,
    }


def cmd_check_json(files: list[str]) -> int:
    worst = 0
    out = []
    for p in files:
        src = Path(p).read_text(encoding="utf-8")
        try:
            r = check_program(parse(src))
        except ParseError as e:
            out.append({"file": p, "ok": False, "diagnostics": [_as_dict(e.diagnostic)]})
            worst = max(worst, 2)
            continue
        out.append(
            {
                "file": p,
                "ok": r.ok,
                "diagnostics": [_as_dict(d) for d in r.all_diagnostics],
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
            what = info.rule.action.replace("_", " ")
            print(
                f"  [{ok}] {what:<11} uses data known at {info.stamp}, trades at {info.event.stamp}"
            )
            print(f"         {A.pretty(info.rule.cond)}")
        if res.assumptions:
            print("\nassumptions")
            for a in res.assumptions:
                print(f"  {a}")
        print()
    _report(r, src, path)
    return 0 if r.ok else 1


def cmd_run(args: argparse.Namespace) -> int:
    code = cmd_explain(argparse.Namespace(file=args.file))
    if code == 0:
        print("\nbacktest engine: coming in milestone 2; this run only checked the strategy")
    return code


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
    issues = nifty.validate(ds.prices) if not ds.prices.is_empty() else []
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
    if not ds.point_in_time_membership:
        print(
            "membership: today's list only (strategies must use `allow survivorship` until history is added)"
        )
    return 0


def cmd_data_check(args: argparse.Namespace) -> int:
    from nick.data import nifty

    ds = nifty.load(Path(args.path))
    issues = nifty.validate(ds.prices)
    print(
        f"{ds.prices.height} rows, {ds.prices['symbol'].n_unique()} symbols, "
        f"{ds.prices['date'].min()!s} to {ds.prices['date'].max()!s}"
    )
    print(
        f"downloaded {ds.meta.get('downloaded_at')}, point-in-time membership: {ds.point_in_time_membership}"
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

    r = sub.add_parser("run", help="check a strategy and run it")
    r.add_argument("file")
    r.set_defaults(fn=cmd_run)

    d = sub.add_parser("data", help="download and inspect market data")
    dsub = d.add_subparsers(dest="data_cmd", required=True)
    dl = dsub.add_parser("download", help="download NIFTY 50 daily data")
    dl.add_argument("--out", default="data/nifty50")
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
    dc = dsub.add_parser("check", help="validate a downloaded dataset")
    dc.add_argument("path", nargs="?", default="data/nifty50")
    dc.set_defaults(fn=cmd_data_check)

    args = ap.parse_args(argv)
    return int(args.fn(args))


if __name__ == "__main__":
    sys.exit(main())
