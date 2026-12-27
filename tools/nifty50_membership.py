"""Turn the monthly NIFTY 50 constituent table into membership intervals.

Source: github.com/vishalvx/nifty-indices-datasets (MIT), datasets/nifty50_weights.csv,
reconstructed from NSE Indices press releases. Dates are the first month-end row
after a change, so they can be a few days to a month late.
"""

import csv
import sys
from datetime import date

RENAMED = {
    "BAJAJAUTO": "BAJAJ-AUTO",
    "MCDOWELL-N": "UNITDSPR",
    "INFRATEL": "INDUSTOWER",
    "IBULHSGFIN": "SAMMAANCAP",
    "SESAGOA": "VEDL",
    "VSNL": "TATACOMM",
    "TATAMOTORS": "TMPV",
    "LTIM": "LTM",
}
# After the source ends. From NSE Indices press releases of 22 Aug 2025 and 10 Aug 2026;
# the March 2026 review changed nothing.
LATER = [
    (date(2025, 9, 30), ["INDIGO", "MAXHEALTH"], ["HEROMOTOCO", "INDUSINDBK"]),
    (date(2026, 9, 30), ["BSE"], ["WIPRO"]),
]


def intervals(rows: list[dict[str, str]]) -> list[tuple[str, str, date, date | None]]:
    names = [k for k in rows[0] if k != "DATE"]
    out = []
    for name in names:
        start = None
        for row in rows:
            d = date.fromisoformat(row["DATE"])
            on = float(row[name] or 0) > 0
            if on and start is None:
                start = d
            elif not on and start is not None:
                out.append((RENAMED.get(name, name), name, start, d))
                start = None
        if start is not None:
            out.append((RENAMED.get(name, name), name, start, None))
    merged: list[tuple[str, str, date, date | None]] = []
    for sym, old, s, e in sorted(out, key=lambda r: (r[0], r[2])):
        if merged and merged[-1][0] == sym and merged[-1][3] == s:
            p = merged.pop()
            merged.append((sym, f"{p[1]}/{old}" if p[1] != old else old, p[2], e))
        else:
            merged.append((sym, old, s, e))
    return merged


def add_later(
    rows: list[tuple[str, str, date, date | None]],
) -> list[tuple[str, str, date, date | None]]:
    for day, joined, left in LATER:
        rows = [(s, o, a, day if s in left and b is None else b) for s, o, a, b in rows]
        rows += [(s, s, day, None) for s in joined]
    return sorted(rows, key=lambda r: (r[0], r[2]))


def main(src: str, dst: str) -> None:
    with open(src) as f:
        rows = list(csv.DictReader(f))
    with open(dst, "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["symbol", "index_symbol", "start", "end"])
        for sym, old, s, e in add_later(intervals(rows)):
            w.writerow([sym, old, s.isoformat(), e.isoformat() if e else ""])


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
