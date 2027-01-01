import re
from pathlib import Path

import pytest

from nick.cli import main

CORPUS = Path(__file__).resolve().parent.parent / "corpus"
BAD = "universe u { NIFTY50_PIT }\nstrategy x on u {\n    entry long when close >\n}\n"
TWO = """\
universe banks { NIFTY50_PIT }
universe all_today { NIFTY50 }

strategy a on banks {
    entry long when close[1] > open[1] execute_at price(next_open)
    allocate 5 stocks equally best by volume
    assume { cost 0% interest 0% }
}

strategy b on all_today {
    entry long when rank(close[1]) > 0.5 execute_at price(open)
    allocate 5 stocks equally best by volume[1]
    assume { cost 0% interest 0% }
}
"""


def test_check_clean(capsys):
    assert main(["check", str(CORPUS / "clean/c01_sma_cross.nick")]) == 0
    assert "no look-ahead" in capsys.readouterr().out


def test_missing_file(tmp_path, capsys):
    missing = str(tmp_path / "missing.nick")
    for command in ("check", "explain", "run", "fmt"):
        assert main([command, missing]) == 2
        output = capsys.readouterr()
        assert output.out == ""
        assert output.err == f"{missing}: there is no such file\n"


def test_missing_file_json(tmp_path, capsys):
    import json

    missing = str(tmp_path / "missing.nick")
    valid = str(CORPUS / "clean/c01_sma_cross.nick")
    assert main(["check", "--format", "json", missing, valid]) == 2
    output = capsys.readouterr()
    assert output.err == ""
    failed, checked = json.loads(output.out)
    assert failed["file"] == missing and not failed["ok"]
    assert failed["diagnostics"] == [] and "there is no such file" in failed["error"]
    assert checked["file"] == valid and checked["ok"]

    assert main(["run", "--format", "json", missing]) == 2
    output = capsys.readouterr()
    assert output.err == ""
    run = json.loads(output.out)
    assert run["file"] == missing and not run["ok"]
    assert run["strategies"] == [] and "there is no such file" in run["error"]


def test_readme_example(tmp_path, capsys):
    source = (CORPUS.parent / "examples/cross.nick").read_text()
    path = tmp_path / "cross.nick"
    path.write_text(source)
    assert main(["check", str(path)]) == 1
    assert "NICK-E001" in capsys.readouterr().err
    path.write_text(source.replace("price(close)", "price(next_open)"))
    assert main(["check", str(path)]) == 0
    assert "cross.nick: cross: no look-ahead" in capsys.readouterr().out


def test_check_leaky(capsys):
    assert main(["check", str(CORPUS / "leaky/l01_same_bar_close.nick")]) == 1
    err = capsys.readouterr().err
    assert "NICK-E001" in err and "help:" in err


def test_check_syntax_error(tmp_path, capsys):
    f = tmp_path / "bad.nick"
    f.write_text(BAD)
    assert main(["check", str(f)]) == 2
    assert "bad.nick:4:1" in capsys.readouterr().err


def test_check_reports_assumptions(capsys):
    assert main(["check", str(CORPUS / "clean/c12_allowed_survivorship.nick")]) == 0
    assert "assumes:" in capsys.readouterr().out


def test_explain(capsys):
    assert main(["explain", str(CORPUS / "clean/c01_sma_cross.nick")]) == 0
    out = capsys.readouterr().out
    assert re.search(r"fast_ma +close of t", out)
    assert "[ok ] enter long" in out


def _dataset(folder):
    from datetime import date, timedelta

    import numpy as np
    import polars as pl

    from nick.data.nifty import Dataset, save

    rng = np.random.default_rng(4)
    days = [date(2020, 1, 1) + timedelta(days=i) for i in range(400)]
    rows = []
    for sym in ["AAA", "BBB", "CCC"]:
        px = 100 * np.cumprod(1 + rng.normal(0.0005, 0.02, len(days)))
        for d, c in zip(days, px, strict=True):
            rows.append(
                {
                    "date": d,
                    "symbol": sym,
                    "open": c,
                    "high": c * 1.01,
                    "low": c * 0.99,
                    "close": c,
                    "volume": 1e5,
                }
            )
    actions = pl.DataFrame(
        schema={"symbol": pl.Utf8, "ex_date": pl.Date, "kind": pl.Utf8, "value": pl.Float64}
    )
    mem = pl.DataFrame(
        {"symbol": ["AAA", "BBB", "CCC"], "start": [days[0]] * 3, "end": [None] * 3},
        schema={"symbol": pl.Utf8, "start": pl.Date, "end": pl.Date},
    )
    save(Dataset(pl.DataFrame(rows), actions, mem, {"membership_point_in_time": True}), folder)


def test_run(tmp_path, capsys):
    data = tmp_path / "data"
    _dataset(data)
    out = tmp_path / "results"
    f = CORPUS / "clean/c01_sma_cross.nick"
    assert main(["run", str(f), "--data", str(data), "--out", str(out)]) == 0
    text = capsys.readouterr().out
    assert "total return" in text and "max drawdown" in text
    assert (out / "sma_cross" / "equity.csv").exists()
    assert (out / "sma_cross" / "trades.csv").exists()
    assert "membership history only goes up to 2020-01-01" in text
    assert main(["run", str(CORPUS / "leaky/l02_future_function.nick"), "--data", str(data)]) == 1
    assert "not run" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("option", "value"),
    [
        ("--start", "2024-13-01"),
        ("--start", "01/02/2024"),
        ("--end", "2023-02-29"),
        ("--end", "20240131"),
    ],
)
def test_run_invalid_date(option, value, capsys):
    import json

    f = str(CORPUS / "clean/c01_sma_cross.nick")
    args = ["run", f, "--data", "sample", option, value]
    assert main(args) == 2
    text = capsys.readouterr().out
    assert len(text.splitlines()) == 1
    assert option in text and value in text and "2024-01-31" in text

    assert main([*args, "--format", "json"]) == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is False and payload["strategies"] == []
    assert payload["file"] == f
    assert option in payload["error"] and "2024-01-31" in payload["error"]


def test_run_empty_date(capsys):
    f = str(CORPUS / "clean/c01_sma_cross.nick")
    assert main(["run", f, "--data", "sample"]) == 0
    full = capsys.readouterr().out
    assert main(["run", f, "--data", "sample", "--start", "", "--end", ""]) == 0
    assert capsys.readouterr().out == full


def test_run_without_data(tmp_path, capsys):
    f = CORPUS / "clean/c01_sma_cross.nick"
    assert main(["run", str(f), "--data", str(tmp_path / "none")]) == 2
    assert "nk data download" in capsys.readouterr().out


def test_run_uses_the_sample_until_there_is_data(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    f = str(CORPUS / "clean/c01_sma_cross.nick")
    assert main(["run", f]) == 0
    text = capsys.readouterr().out
    assert "practice prices, all made up: 60 stocks" in text and "real markets" in text
    assert "nk data nse" in text and "membership history" not in text
    _dataset(tmp_path / "data/nifty50")
    assert main(["run", f]) == 0
    assert "made up" not in capsys.readouterr().out
    assert main(["run", f, "--data", "sample"]) == 0
    assert "made up" in capsys.readouterr().out


def test_run_reports_conflicts(tmp_path, capsys):
    data = tmp_path / "data"
    _dataset(data)
    f = tmp_path / "c.nick"
    f.write_text(
        "universe u { NIFTY50_PIT }\nstrategy c on u {\n"
        "entry long when close > 0 execute_at price(next_open)\n"
        "exit when close > 0 execute_at price(next_open)\n"
        "allocate 2 stocks equally best by close assume { cost 0% interest 0% }\n}\n"
    )
    assert main(["run", str(f), "--data", str(data), "--out", str(tmp_path / "r")]) == 1
    assert "on_conflict_exit" in capsys.readouterr().out


def test_check_json(tmp_path, capsys):
    import json

    bad = tmp_path / "bad.nick"
    bad.write_text(BAD)
    files = [
        str(CORPUS / "clean/c01_sma_cross.nick"),
        str(CORPUS / "leaky/l01_same_bar_close.nick"),
    ]
    assert main(["check", "--format", "json", *files, str(bad)]) == 2
    res = json.loads(capsys.readouterr().out)
    assert [r["ok"] for r in res] == [True, False, False]
    d = res[1]["diagnostics"][0]
    assert d["code"] == "NICK-E001" and d["line"] == 7 and d["col"] == 21 and d["help"]
    assert res[2]["diagnostics"][0]["line"] == 4


def test_two_strategies_in_one_file(tmp_path, capsys):
    f = tmp_path / "two.nick"
    f.write_text(TWO)
    assert main(["check", str(f)]) == 1
    cap = capsys.readouterr()
    assert "two.nick: a: no look-ahead" in cap.out
    assert "two.nick: b: 1 error(s)" in cap.err and "NICK-E008" in cap.err
    assert main(["explain", str(f)]) == 1
    out = capsys.readouterr().out
    assert "strategy a on banks (NIFTY50_PIT)" in out and "strategy b on all_today (NIFTY50)" in out


def test_json_lists_strategies(tmp_path, capsys):
    import json

    f = tmp_path / "two.nick"
    f.write_text(TWO)
    main(["check", "--format", "json", str(f)])
    [res] = json.loads(capsys.readouterr().out)
    assert res["strategies"] == [
        {"name": "a", "universe": "banks", "ok": True},
        {"name": "b", "universe": "all_today", "ok": False},
    ]


def test_membership_note_uses_builtin_coverage():
    from datetime import date

    import polars as pl

    from nick.cli import _membership_known_until
    from nick.data import nifty

    class D:
        def __init__(self, meta):
            self.membership = nifty.read_membership()
            self.meta = meta

    assert _membership_known_until(D({})) == nifty.BUILTIN_MEMBERSHIP_UNTIL
    assert str(_membership_known_until(D({"membership_until": "2024-01-31"}))) == "2024-01-31"
    old = D({})
    old.membership = old.membership.filter(old.membership["start"] <= date(2025, 4, 1))
    first = {date(2025, 3, 28): date(2025, 4, 1)}  # the date it had then
    old.membership = old.membership.with_columns(pl.col("start", "end").replace(first))
    old.membership = old.membership.with_columns(
        pl.when(pl.col("end") > date(2025, 4, 1)).then(None).otherwise(pl.col("end")).alias("end")
    )
    assert _membership_known_until(old) == date(2025, 8, 31)


def test_best_by_that_ties_is_noted(tmp_path, capsys):
    data = tmp_path / "data"
    _dataset(data)
    src = (CORPUS / "clean/c04_gap_at_close.nick").read_text().replace("10 stocks", "1 stocks")
    f = tmp_path / "gap.nick"
    for extra, noted in (("best by 1", True), ("best by momentum(close, 20)[1]", False)):
        f.write_text(src.replace("best by momentum(close, 20)[1]", extra))
        assert main(["run", str(f), "--data", str(data), "--out", str(tmp_path / "r")]) == 0
        assert ("picked by name" in capsys.readouterr().out) is noted


def test_run_json(tmp_path, capsys):
    import json

    data = tmp_path / "data"
    _dataset(data)
    out = tmp_path / "results"
    f = tmp_path / "two_clean.nick"
    f.write_text(
        "universe u { NIFTY50_PIT }\n"
        "strategy first on u {\n"
        "    entry long when close[1] > open[1] execute_at price(next_open)\n"
        "    exit when close[1] < open[1] execute_at price(next_open)\n"
        "    allocate 2 stocks equally best by volume[1]\n"
        "    assume { cost 0% interest 0% }\n"
        "}\n"
        "strategy second on u {\n"
        "    entry long when close[1] < 0 execute_at price(next_open)\n"
        "    allocate 2 stocks equally best by volume[1]\n"
        "    assume { cost 0% interest 0% }\n"
        "}\n"
    )
    assert main(["run", str(f), "--data", str(data), "--out", str(out), "--format", "json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["file"] == str(f)
    assert [s["name"] for s in payload["strategies"]] == ["first", "second"]

    first, second = payload["strategies"]
    assert first["ok"] is True
    assert first["universe"] == "u"
    assert first["capital"] == 1_000_000.0
    assert first["period"]["days"] == 400
    assert Path(first["saved"]["equity"]).exists()
    assert Path(first["saved"]["trades"]).exists()
    expected_keys = {
        "final_value",
        "total_return",
        "cagr",
        "volatility",
        "sharpe",
        "max_drawdown",
        "trades",
        "win_rate",
        "costs_paid",
        "interest",
        "short_fees",
    }
    assert set(first["results"]) == expected_keys
    assert isinstance(first["results"]["trades"], int)
    # No trades triggered in `second`: NaN metrics serialize as JSON null
    assert second["results"]["trades"] == 0
    assert second["results"]["win_rate"] is None
    assert second["results"]["sharpe"] is None

    # JSON numbers agree with text output for the same strategy
    assert main(["run", str(f), "--data", str(data), "--out", str(out), "--strategy", "first"]) == 0
    text = capsys.readouterr().out
    assert f"final value    {first['results']['final_value']:,.0f}" in text
    assert f"total return   {first['results']['total_return'] * 100:.1f}%" in text
    assert f"trades         {first['results']['trades']}" in text

    # Error cases still emit valid JSON and preserve exit codes
    assert (
        main(
            [
                "run",
                str(CORPUS / "leaky/l02_future_function.nick"),
                "--data",
                str(data),
                "--format",
                "json",
            ]
        )
        == 1
    )
    leaky = json.loads(capsys.readouterr().out)
    assert leaky["ok"] is False and leaky["diagnostics"]

    assert main(["run", str(f), "--data", str(tmp_path / "missing"), "--format", "json"]) == 2
    missing = json.loads(capsys.readouterr().out)
    assert missing["ok"] is False and "nk data download" in missing["error"]


def test_run_json_warnings_and_assumptions(tmp_path, capsys):
    import json

    data = tmp_path / "data"
    _dataset(data)
    meta_path = data / "meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    meta["source"] = "Yahoo Finance"
    meta_path.write_text(json.dumps(meta), encoding="utf-8")

    out = tmp_path / "results"
    f = tmp_path / "esg_surv.nick"
    f.write_text(
        "universe u { NIFTY50 }\n"
        "strategy s on u {\n"
        "    allow survivorship\n"
        "    data esg = esg.score known_at(publish_date + 1)\n"
        "    entry long when rank(esg) > 0.7 and close[1] > open[1] execute_at price(next_open)\n"
        "    exit when close[1] < open[1] execute_at price(next_open)\n"
        "    allocate 2 stocks equally best by volume[1]\n"
        "    assume { cost 0% interest 0% }\n"
        "}\n"
    )
    assert main(["run", str(f), "--data", str(data), "--out", str(out), "--format", "json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    strat = payload["strategies"][0]
    assert any("old dividends" in n for n in strat["notes"]), strat["notes"]
    assert any("`esg` is empty" in n for n in strat["notes"]), strat["notes"]
    assert any("survivorship" in a for a in strat["assumptions"]), strat["assumptions"]


def test_run_notes_and_saved_files_agree_between_formats(tmp_path, capsys):
    import json

    data = tmp_path / "data"
    _dataset(data)
    meta_path = data / "meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    meta["source"] = "Yahoo Finance"
    meta_path.write_text(json.dumps(meta), encoding="utf-8")
    f = tmp_path / "notes.nick"
    f.write_text(
        "universe u { NIFTY50_PIT }\n"
        "strategy s on u {\n"
        "    data esg = esg.score known_at(publish_date + 1)\n"
        "    entry long when rank(esg) > 0.7 and close[1] > open[1] execute_at price(next_open)\n"
        "    exit when close[1] < open[1] execute_at price(next_open)\n"
        "    allocate 2 stocks equally best by volume[1]\n"
        "    assume { cost 0% interest 0% }\n"
        "}\n"
    )
    args = ["run", str(f), "--data", str(data)]
    text_out = tmp_path / "text"
    json_out = tmp_path / "json"
    assert main([*args, "--out", str(text_out)]) == 0
    text = capsys.readouterr().out
    assert main([*args, "--out", str(json_out), "--format", "json"]) == 0
    notes = json.loads(capsys.readouterr().out)["strategies"][0]["notes"]
    text_notes = [
        line.removeprefix("  note         ")
        for line in text.splitlines()
        if line.startswith(("  note         ", "warning:", "note:"))
    ]
    assert notes == text_notes
    assert any("old dividends" in n for n in notes)
    assert any("`esg` is empty" in n for n in notes)
    assert any("membership history" in n for n in notes)
    for filename in ("equity.csv", "trades.csv"):
        assert (text_out / "s" / filename).read_bytes() == (json_out / "s" / filename).read_bytes()
