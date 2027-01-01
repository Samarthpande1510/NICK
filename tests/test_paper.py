import copy
import json
import re
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import polars as pl
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "benchmarks"))
import test9_paper as t9

from nick.parser import parse

FIRST = date(2026, 11, 2)
STOCKS = [
    "AXISBANK",
    "CIPLA",
    "HDFCBANK",
    "INFY",
    "ITC",
    "LT",
    "MARUTI",
    "RELIANCE",
    "SBIN",
    "TCS",
    "TITAN",
    "WIPRO",
]


@pytest.mark.parametrize(
    "text, parts",
    [
        ("DIV - RS 2.50 PER SH", [("dividend", None, 2.5)]),
        ("DIV-RE0.20/SPLDIV-RE0.10", [("dividend", None, 0.2 + 0.1)]),
        ("INTDVSPDVRS 7.50 & 86.50", [("dividend", None, 94.0)]),
        ("BONUS 1:2", [("bonus", 1.5, None)]),
        ("FV SPLT FRM RS 5 TO RE 1", [("split", 5.0, None)]),
    ],
)
def test_reads_nse_purposes(text, parts):
    assert t9.read_purpose(text) == (parts, True)


@pytest.mark.parametrize("text", ["RIGHTS 1:9 @ PRM RS 91", "CAPITAL REDUCTION", "DIVIDEND"])
def test_says_when_it_cant_read_one(text):
    assert not t9.read_purpose(text)[1]


def action(ex, purpose, symbol="TCS"):
    return {"SYMBOL": symbol, "SERIES": "EQ", "EX_DT": ex, "PURPOSE": purpose}


def test_the_list_of_the_ex_date_counts():
    lists = {
        date(2026, 6, 11): [action("2026-06-12", "DIV - RS 6 PER SH")],
        date(2026, 6, 12): [
            action("2026-06-12", "DIV - RS 4 PER SH"),
            action("12/06/2026", "SPLDIV - RS 1 PER SH"),
        ],
    }
    ev, problems = t9.events(lists, {"TCS"}, date(2026, 6, 15))
    assert not problems
    assert ev.select("date", "cash").rows() == [(date(2026, 6, 12), 5.0)]
    ev, _ = t9.events({date(2026, 6, 11): lists[date(2026, 6, 11)]}, {"TCS"}, date(2026, 6, 12))
    assert ev["cash"].to_list() == [6.0]


def new_words(source):
    if "on conflict exit" in source:
        source = source.replace("    on conflict exit\n", "")
        source = re.sub(r"(entry long .*)", r"\1 on_conflict_exit", source)
    return parse(source.replace("cash earns", "interest"))


@pytest.fixture
def market(tmp_path, monkeypatch):
    # the test's own rules are frozen in the wording they started with
    monkeypatch.setattr(t9, "parse", new_words)
    days = [date(2025, 11, 3) + timedelta(days=i) for i in range(420)]
    days = [d for d in days if d.weekday() < 5]
    rng = np.random.default_rng(1)
    rows = []
    for s in STOCKS:
        close = 1000 * np.exp(np.cumsum(rng.normal(0, 0.025, len(days))))
        rows += [
            {
                "date": d,
                "symbol": s,
                "open": c * 1.001,
                "high": c * 1.01,
                "low": c * 0.99,
                "close": c,
                "volume": 1e6,
            }
            for d, c in zip(days, close.tolist(), strict=True)
        ]
    m = t9.Market.__new__(t9.Market)
    m.home, m.first, m.today = tmp_path, FIRST, days[-1]
    m.symbols, m.days = set(STOCKS), days
    m.prices = pl.DataFrame(rows).sort("symbol", "date")
    m.lists = {d: [action("2026-12-10", "DIV - RS 20 PER SH", "ITC")] for d in days}
    monkeypatch.setattr(t9, "members_on", lambda home, d, today: STOCKS)
    monkeypatch.setattr(t9, "index_closes", lambda home, d: {"Nifty 50": 1.0})
    return m


def test_every_plan_is_what_happens_next(market, tmp_path):
    traded = 0
    for d in [d for d in market.days if d >= FIRST]:
        r = t9.record(tmp_path, market, d, datetime.combine(d, t9.OPEN, t9.IST))
        assert r["on_time"]
        for s in r["strategies"].values():
            assert s["differences"] == []
            traded += len(s["plan"]["buy"]) + len(s["plan"]["sell"])
    assert traded >= 10
    t9.publish(tmp_path, tmp_path / "public")
    orders = (tmp_path / "public" / "orders.csv").read_text().splitlines()
    checks = (tmp_path / "public" / "checks.csv").read_text().splitlines()
    assert len(orders) == len(checks) + 3
    assert all(x.split(",")[4] == "yes" for x in checks[1:])
    logs = sorted((tmp_path / "log").glob("*.json"))
    assert len((tmp_path / "hashes.txt").read_text().splitlines()) == len(logs)
    with pytest.raises(FileExistsError):
        t9.record(tmp_path, market, d, datetime.combine(d, t9.OPEN, t9.IST))


def test_a_changed_past_shows(market):
    days = [d for d in market.days if d >= FIRST]
    program = new_words((t9.HERE / "paper" / "trend.nick").read_text())
    a, b = days[-2], days[-1]
    before = t9.follow(program, market.panel(a)[0], FIRST)
    now = t9.follow(program, market.panel(b)[0], FIRST)
    assert t9.compare(before, now, str(b)) == []
    wrong = copy.deepcopy(before)
    wrong["plan"]["buy"] = {"NOTHERE": 1}
    wrong["values"][str(a)] += 1
    out = t9.compare(json.loads(json.dumps(wrong)), now, str(b))
    assert any("NOTHERE" in x for x in out) and any("the value on" in x for x in out)


def test_late_records_are_marked(market, tmp_path):
    a, b = [d for d in market.days if d >= FIRST][:2]
    assert not t9.record(tmp_path, market, a, datetime.combine(b, t9.OPEN, t9.IST))["on_time"]
