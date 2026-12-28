"""Turn the monthly NIFTY 50 constituent table into membership intervals.

Source: github.com/vishalvx/nifty-indices-datasets (MIT), datasets/nifty50_weights.csv,
reconstructed from NSE Indices press releases. Its dates are often a few days off, and up
to a month early or late, so REAL_DATES has the days on which NSE made the change.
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

# Date in the source and the real one, from press releases (niftyindices.com/Press_Release/)
# and news of the time. Later ones agree with the daily index (benchmarks, test 7).
REAL_DATES = {
    date(2009, 4, 1): date(2009, 3, 27),
    date(2009, 10, 1): date(2009, 10, 22),
    date(2010, 4, 1): date(2010, 4, 8),
    date(2011, 3, 28): date(2011, 3, 25),
    date(2011, 10, 1): date(2011, 10, 10),
    date(2012, 4, 1): date(2012, 4, 27),
    date(2012, 10, 1): date(2012, 9, 28),
    date(2013, 10, 4): date(2013, 9, 27),
    date(2014, 9, 26): date(2014, 9, 19),
    date(2017, 4, 1): date(2017, 3, 31),
    date(2017, 5, 29): date(2017, 5, 26),
    date(2017, 10, 3): date(2017, 9, 29),
    date(2018, 4, 1): date(2018, 4, 2),
    date(2018, 10, 1): date(2018, 9, 28),
    date(2019, 4, 1): date(2019, 3, 29),
    date(2019, 8, 27): date(2019, 9, 27),
    date(2023, 7, 1): date(2023, 7, 13),
    date(2024, 10, 1): date(2024, 9, 30),
    date(2025, 4, 1): date(2025, 3, 28),
}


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


def real_dates(
    rows: list[tuple[str, str, date, date | None]],
) -> list[tuple[str, str, date, date | None]]:
    return [
        (s, o, REAL_DATES.get(a, a), REAL_DATES.get(b, b) if b else None) for s, o, a, b in rows
    ]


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
        for sym, old, s, e in add_later(real_dates(intervals(rows))):
            w.writerow([sym, old, s.isoformat(), e.isoformat() if e else ""])


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
