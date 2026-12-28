import json
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pytest

from nick import ast as A
from nick.checker import check_program
from nick.cli import main
from nick.data.nifty import to_panel
from nick.data.own import CsvError, Files, read, read_members, read_prices
from nick.diagnostics import Code
from nick.parser import ParseError, parse

HEAD = "date,symbol,open,high,low,close,volume\n"
STRATEGY = """
strategy s on mine {
    entry long when close > open execute_at price(next_open)
    exit when close < open execute_at price(next_open)
    allocate 2 stocks equally best by volume
    assume { cost 0% cash earns 0% }
}
"""


def write(folder: Path, name: str, text: str) -> Path:
    path = folder / name
    path.write_text(text, encoding="utf-8")
    return path


def prices(folder: Path, text: str):
    return read_prices(write(folder, "p.csv", text))[0]


def random_prices(symbols=("AAA", "BBB", "CCC"), days=300, weekends=True) -> str:
    rng = np.random.default_rng(3)
    out = [HEAD]
    for sym in symbols:
        close = 100 * np.cumprod(1 + rng.normal(0, 0.02, days))
        for i, c in enumerate(close):
            d = date(2020, 1, 1) + timedelta(days=i)
            o = c * (1 + rng.normal(0, 0.01))
            if weekends or d.weekday() < 5:
                hi, lo = max(o, c) * 1.01, min(o, c) * 0.99
                out.append(
                    f"{d},{sym},{o:.4f},{hi:.4f},{lo:.4f},{c:.4f},{rng.integers(1000, 9000)}\n"
                )
    return "".join(out)


# ---- reading prices


def test_columns_in_any_order_and_case(tmp_path):
    p = prices(
        tmp_path,
        "\ufeffTicker, Close ,LOW,High,Open,Vol,Date,Adj Close\nAAA,11,9,12,10,100,2024-01-02,5\n",
    )
    assert p.row(0) == (date(2024, 1, 2), "AAA", 10, 12, 9, 11, 100)


def test_one_stock_takes_its_name_from_the_file(tmp_path):
    f = write(tmp_path, "BTC-USD.csv", "Date,Open,High,Low,Close,Volume\n2024-01-06,1,2,1,2,3\n")
    assert read_prices(f)[0]["symbol"].to_list() == ["BTC-USD"]


def test_a_folder_has_one_file_per_stock(tmp_path):
    for s in ("AAA", "BBB"):
        write(tmp_path, f"{s}.csv", "date,open,high,low,close\n2024-01-02,1,2,1,2\n")
    p, notes = read_prices(tmp_path)
    assert p["symbol"].to_list() == ["AAA", "BBB"]
    assert "no volume in AAA.csv, BBB.csv" in notes[0]
    with pytest.raises(CsvError, match=r"no \.csv files"):
        (tmp_path / "empty").mkdir()
        read_prices(tmp_path / "empty")


@pytest.mark.parametrize(
    "text",
    [
        "2024-01-31",
        "20240131",
        "2024/01/31",
        "31-01-2024",
        "31/01/2024",
        "01/31/2024",
        "31-Jan-2024",
        "31.01.2024",
        '"Jan 31, 2024"',
        "2024-01-31 00:00:00+05:30",
        "2024-01-31T00:00:00Z",
    ],
)
def test_date_styles(tmp_path, text):
    p = prices(tmp_path, HEAD + f"{text},A,1,1,1,1,1\n")
    assert p["date"].to_list() == [date(2024, 1, 31)]


def test_day_or_month_first_is_settled_by_the_whole_file(tmp_path):
    p = prices(tmp_path, HEAD + "03/04/2024,A,1,1,1,1,1\n13/04/2024,A,1,1,1,1,1\n")
    assert p["date"].to_list() == [date(2024, 4, 3), date(2024, 4, 13)]
    with pytest.raises(CsvError, match="day first or month first"):
        prices(tmp_path, HEAD + "03/04/2024,A,1,1,1,1,1\n05/04/2024,A,1,1,1,1,1\n")


@pytest.mark.parametrize(
    "text, value",
    [
        ("1234.5", 1234.5),
        ('"1,234.50"', 1234.5),
        ('"1,23,456"', 123456),
        ("₹99", 99),
        ("1e3", 1000),
    ],
)
def test_number_styles(tmp_path, text, value):
    p = prices(tmp_path, HEAD + f"2024-01-31,A,{text},{text},{text},{text},1.5M\n")
    assert p["close"][0] == value and p["volume"][0] == 1.5e6


def test_tabs_and_semicolons(tmp_path):
    for sep in ";\t":
        text = (HEAD + "2024-01-31,A,1.5,2,1,2,5\n").replace(",", sep)
        assert prices(tmp_path, text)["open"][0] == 1.5


def test_missing_prices_stay_missing(tmp_path):
    p = prices(tmp_path, HEAD + "2024-01-30,A,,2,1,2,\n2024-01-31,A,null,null,null,null,0\n")
    assert p.height == 1 and p["open"][0] is None and p["volume"][0] is None


@pytest.mark.parametrize(
    "text, says",
    [
        ("", "the file is empty"),
        (HEAD, "no rows"),
        ("date,symbol,open,high,low,adj close\n", "no `close` column"),
        ("date,symbol,ticker,open,high,low,close\n1,1,1,1,1,1,1\n", "could both be the symbol"),
        (HEAD + "2024-01-31,A,1,1,1\n", "line 2 has 5 values"),
        (HEAD + "2024-01-31,,1,1,1,1,1\n", "no symbol on line 2"),
        (HEAD + ",A,1,1,1,1,1\n", "no date on line 2"),
        (HEAD + "2024-01-31,A,1,1,1,1,1\n2024-02-31,A,1,1,1,1,1\n", "`2024-02-31` on line 3"),
        (HEAD + "31-01-24,A,1,1,1,1,1\n", "can't read the date"),
        (HEAD + "2024-01-31 09:15,A,1,1,1,1,1\n", "one row per day"),
        (HEAD + "2024-01-31 18:30:00+00:00,A,1,1,1,1,1\n", "one row per day"),
        (HEAD + "2024-01-31,A,1,1,1,abc,1\n", "can't read the close `abc` on line 2"),
        (HEAD + '2024-01-31,A,1,1,1,"12,50",1\n', "can't read the close `12,50`"),
        (HEAD + "2024-01-31,A,1,1,1,inf,1\n", "can't read the close"),
        (HEAD + "2024-01-31,A,1,1,1,-5,1\n", "zero or less on line 2"),
        (HEAD + "2024-01-31,A,1,1,1,1,1\n" * 2, "A has 2 rows for 2024-01-31 (lines 2, 3)"),
        (HEAD + "2024-01-31,A,,,,,1\n", "no row has a price"),
    ],
)
def test_bad_files_say_what_is_wrong(tmp_path, text, says):
    with pytest.raises(CsvError) as e:
        prices(tmp_path, text)
    assert says in str(e.value)


def test_not_a_text_file(tmp_path):
    (tmp_path / "x.csv").write_bytes(b"PK\x03\x04\xff\xfe\x00")
    with pytest.raises(CsvError, match="isn't a CSV text file"):
        read_prices(tmp_path / "x.csv")
    with pytest.raises(CsvError, match="no such file"):
        read_prices(tmp_path / "nothing.csv")


# ---- members, splits and dividends


def test_members_decide_who_can_be_bought(tmp_path):
    p = write(tmp_path, "p.csv", random_prices(days=10))
    m = write(
        tmp_path,
        "m.csv",
        "symbol,start,end\nAAA,2020-01-01,2020-01-05\nBBB,2020-01-03,\nZZZ,2020-01-01,\n",
    )
    ds, notes = read(Files(p, m))
    panel = to_panel(ds)
    assert ds.point_in_time_membership
    assert panel.member[:, 0].tolist() == [True] * 4 + [False] * 6
    assert panel.member[:, 1].tolist() == [False] * 2 + [True] * 8
    assert not panel.member[:, 2].any()
    assert any("ZZZ" in n and "no prices" in n for n in notes)
    assert any("CCC" in n and "never a member" in n for n in notes)


def test_bad_members(tmp_path):
    with pytest.raises(CsvError, match="end isn't after the start on line 2"):
        read_members(write(tmp_path, "m.csv", "symbol,start,end\nA,2020-01-05,2020-01-05\n"))
    p = write(tmp_path, "p.csv", random_prices(days=5))
    with pytest.raises(CsvError, match="none of these stocks"):
        read(Files(p, write(tmp_path, "m.csv", "symbol,start,end\nZ,2020-01-05,\n")))


SPLIT = HEAD + (
    "2024-01-01,A,100,100,100,100,1\n2024-01-02,A,100,100,100,100,1\n2024-01-03,A,50,50,50,50,1\n"
)


def test_splits_and_dividends_reach_the_panel(tmp_path):
    p = write(tmp_path, "p.csv", SPLIT)
    s = write(tmp_path, "s.csv", "date,symbol,ratio\n2024-01-03,A,2\n")
    d = write(tmp_path, "d.csv", "date,symbol,amount\n2024-01-02,A,10\n2024-01-02,Q,1\n")
    ds, notes = read(Files(p, splits=s, dividends=d))
    acts = to_panel(ds).actions
    assert [(a.ex_bar, round(a.ratio, 4), a.split) for a in acts] == [
        (1, round(100 / 90, 4), 1.0),
        (2, 2.0, 2.0),
    ]
    assert not ds.meta["issues"] and any("Q" in n for n in notes)


def test_a_split_that_the_prices_already_include_is_refused(tmp_path):
    p = write(tmp_path, "p.csv", SPLIT.replace(",100", ",50"))
    s = write(tmp_path, "s.csv", "date,symbol,ratio\n2024-01-03,A,2\n")
    with pytest.raises(CsvError, match="already changed for later splits"):
        read(Files(p, splits=s))
    with pytest.raises(CsvError, match="ratio must be above 0"):
        read(Files(p, splits=write(tmp_path, "s.csv", "date,symbol,ratio\n2024-01-03,A,0\n")))


def test_nse_events_dont_touch_your_stocks(tmp_path):
    p = write(tmp_path, "p.csv", HEAD + "2023-06-01,HDFC,1,1,1,1,1\n2023-08-01,HDFC,1,1,1,1,1\n")
    assert to_panel(read(Files(p))[0]).endings == []


def test_markets_that_never_close_have_365_days(tmp_path):
    p = write(tmp_path, "p.csv", random_prices())
    assert to_panel(read(Files(p))[0]).days_a_year == 365
    p = write(tmp_path, "p.csv", random_prices(weekends=False))
    assert to_panel(read(Files(p))[0]).days_a_year == 252


def test_a_csv_gives_the_same_result_as_the_built_in_data(tmp_path):
    from nick.data.nifty import SAMPLE, load
    from nick.engine import Backtest

    ds = load(SAMPLE)
    ds.prices.write_csv(tmp_path / "p.csv")
    ds.membership.write_csv(tmp_path / "m.csv")
    acts = ds.actions.rename({"ex_date": "date"})
    for kind, col in (("split", "ratio"), ("dividend", "amount")):
        rows = acts.filter(acts["kind"] == kind).rename({"value": col})
        rows.select("date", "symbol", col).write_csv(tmp_path / f"{kind}.csv")
    mine, _ = read(Files(*(tmp_path / f"{n}.csv" for n in ("p", "m", "split", "dividend"))))
    [a, b] = [
        Backtest(parse("universe mine { " + u + " }" + STRATEGY).strategy(), to_panel(d)).run()
        for u, d in (("NIFTY50_PIT", ds), ("prices(p.csv), members(m.csv)", mine))
    ]
    assert len(a.trades) > 50 and a.trades == b.trades
    assert a.equity.tolist() == b.equity.tolist()


# ---- the language


def universe(files: str, extra: str = ""):
    source = f"universe mine {{ {files} }}" + STRATEGY.replace("mine {", "mine { " + extra)
    return check_program(parse(source))


def test_file_names():
    r = parse('universe mine { prices(data/small-caps.csv), members("who is in.csv"), }' + STRATEGY)
    u = r.strategies[0].of_type(A.Universe)[0]
    assert (u.file("prices"), u.file("members")) == ("data/small-caps.csv", "who is in.csv")
    assert u.file("splits") is None


def test_members_make_it_point_in_time():
    r = universe("prices(p.csv), members(m.csv)")
    assert r.ok and "as they were traded" in r.assumptions[0]
    r = universe("prices(p.csv)")
    assert [d.code for d in r.errors] == [Code.E008]
    assert "members(members.csv)" in (r.errors[0].help or "")
    r = universe("prices(p.csv)", "allow survivorship")
    assert r.ok and any("same stocks" in a for a in r.assumptions)
    r = universe("prices(p.csv), members(m.csv)", "allow adjusted_prices")
    assert r.ok and "changed for later splits" in r.assumptions[0]


@pytest.mark.parametrize(
    "files, code",
    [
        ("members(m.csv)", Code.E105),
        ("prices(a.csv), prices(b.csv), members(m.csv)", Code.E104),
        ('prices(""), members(m.csv)', Code.E106),
    ],
)
def test_wrong_file_lists(files, code):
    assert code in {d.code for d in universe(files).errors}


@pytest.mark.parametrize(
    "files, says",
    [
        ("prices(my file.csv)", "double quotes"),
        ("prices(a.csv) members(b.csv)", "comma"),
        ('prices "a.csv"', "brackets"),
        ("price(a.csv)", "prices(my_file.csv)"),
    ],
)
def test_typing_mistakes(files, says):
    with pytest.raises(ParseError) as e:
        universe(files)
    assert says in (e.value.diagnostic.help or "")


# ---- nk


def test_run_on_your_own_files(tmp_path, capsys, monkeypatch):
    folder = tmp_path / "work"
    folder.mkdir()
    write(folder, "p.csv", random_prices())
    write(folder, "m.csv", "symbol,start,end\nAAA,2020-01-01,\nBBB,2020-03-01,2020-06-01\n")
    f = write(folder, "s.nick", "universe mine { prices(p.csv), members(m.csv) }" + STRATEGY)
    monkeypatch.chdir(tmp_path)
    assert main(["run", str(f), "--out", str(tmp_path / "r")]) == 0
    text = capsys.readouterr().out
    assert "p.csv: 3 stocks, 2020-01-01 to 2020-10-26" in text and "total return" in text
    assert "made-up" not in text and "nk data" not in text and "membership history" not in text
    bought = {
        (r.split(",")[0], r.split(",")[2])
        for r in (tmp_path / "r/s/trades.csv").read_text().splitlines()[1:]
    }
    assert {s for s, _ in bought} == {"AAA", "BBB"}
    assert all("2020-03-02" <= d <= "2020-06-01" for s, d in bought if s == "BBB")

    main(["run", str(f), "--data", "sample", "--out", str(tmp_path / "r")])
    assert "`--data` isn't used" in capsys.readouterr().out
    (folder / "m.csv").unlink()
    assert main(["run", str(f)]) == 2
    assert "m.csv: there is no such file" in capsys.readouterr().out


def test_your_files_and_the_nifty_in_one_strategy_file(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    write(tmp_path, "p.csv", random_prices())
    both = (
        "universe mine { prices(p.csv) }\nuniverse nifty { NIFTY50_PIT }\n"
        + STRATEGY.replace("mine {", "mine { allow survivorship")
        + STRATEGY.replace("strategy s on mine", "strategy n on nifty")
    )
    f = write(tmp_path, "b.nick", both)
    assert main(["run", str(f)]) == 0
    text = capsys.readouterr().out
    assert "3 stocks" in text and "60 stocks" in text
    assert main(["run", str(f), "--strategy", "nope"]) == 1
    assert "no strategy named nope" in capsys.readouterr().out


def test_data_flag_points_csv_users_to_the_universe(tmp_path, capsys):
    f = write(tmp_path, "n.nick", "universe mine { NIFTY50_PIT }" + STRATEGY)
    assert main(["run", str(f), "--data", "p.csv"]) == 2
    assert "prices(p.csv)" in capsys.readouterr().out


def test_data_check_reads_a_csv(tmp_path, capsys):
    f = write(tmp_path, "p.csv", random_prices(days=5))
    assert main(["data", "check", str(f)]) == 0
    assert "15 rows, 3 symbols, 2020-01-01 to 2020-01-05" in capsys.readouterr().out
    write(tmp_path, "p.csv", HEAD + "2024-01-31,A,5,4,5,5,1\n")
    assert main(["data", "check", str(f)]) == 1
    assert "high below open/close" in capsys.readouterr().out
    write(tmp_path, "p.csv", "a,b\n1,2\n")
    assert main(["data", "check", str(f)]) == 2


def test_check_json_with_own_files(tmp_path, capsys):
    f = write(tmp_path, "s.nick", "universe mine { prices(p.csv) }" + STRATEGY)
    assert main(["check", "--format", "json", str(f)]) == 1
    [res] = json.loads(capsys.readouterr().out)
    assert res["diagnostics"][0]["code"] == "NICK-E008"
