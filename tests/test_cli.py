import re
from pathlib import Path

from nick.cli import main

CORPUS = Path(__file__).resolve().parent.parent / "corpus"
BAD = "universe u { NIFTY50_PIT }\nstrategy x on u {\n    entry long when close >\n}\n"
TWO = """\
universe banks { NIFTY50_PIT }
universe all_today { NIFTY50 }

strategy a on banks {
    entry long when close[1] > open[1] execute_at price(next_open)
}

strategy b on all_today {
    entry long when rank(close[1]) > 0.5 execute_at price(open)
}
"""


def test_check_clean(capsys):
    assert main(["check", str(CORPUS / "clean/c01_sma_cross.nick")]) == 0
    assert "no look-ahead" in capsys.readouterr().out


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


def test_run(capsys):
    assert main(["run", str(CORPUS / "clean/c01_sma_cross.nick")]) == 0
    assert "milestone 2" in capsys.readouterr().out
    assert main(["run", str(CORPUS / "leaky/l02_future_function.nick")]) == 1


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
