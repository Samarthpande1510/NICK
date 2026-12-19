from pathlib import Path

from nick.cli import main

CORPUS = Path(__file__).resolve().parent.parent / "corpus"


def test_check_clean(capsys):
    assert main(["check", str(CORPUS / "clean/c01_sma_cross.nick")]) == 0
    assert "no look-ahead" in capsys.readouterr().out


def test_check_leaky(capsys):
    assert main(["check", str(CORPUS / "leaky/l01_same_bar_close.nick")]) == 1
    err = capsys.readouterr().err
    assert "NICK-E001" in err and "help:" in err


def test_check_syntax_error(tmp_path, capsys):
    f = tmp_path / "bad.nick"
    f.write_text("strategy x\nentry long when close >\n")
    assert main(["check", str(f)]) == 2
    assert "bad.nick:2:24" in capsys.readouterr().err


def test_check_reports_assumptions(capsys):
    assert main(["check", str(CORPUS / "clean/c12_allowed_survivorship.nick")]) == 0
    assert "assumes:" in capsys.readouterr().out


def test_explain(capsys):
    assert main(["explain", str(CORPUS / "clean/c01_sma_cross.nick")]) == 0
    out = capsys.readouterr().out
    assert "fast_ma  close of t" in out
    assert "[ok ] enter long" in out
