import random
import re
from pathlib import Path

import pytest

from nick.cli import main
from nick.format import _content, format_source
from nick.parser import ParseError, parse_tree

FILES = sorted((Path(__file__).resolve().parent.parent / "corpus").rglob("*.nick"))

MESSY = """\
// top
universe   nifty{NIFTY50_PIT}
universe mine {prices( a.csv ),
 members("b c.csv") # who
  }
# about a
strategy a   on nifty{ # tail
    int fast=20
    float  t = -0.5


    signal   x@close[1]=sma( close,fast ,center=false)*2**-x[ 1 ]+(1-y)   # trailing
    signal long_name = close
    data e=esg.score known_at( publish_date+1 )
    entry   long when not(x>1) and
        x<3
            execute_at price( next_open )  add_upto 2
 times on_conflict_exit exit when x<1 execute_at price(open)
    rule_when_holding(pnl,bars_held){exit when -pnl>0.1 execute_at price(open)}
    assume{cost 10bps  interest 6 %
    # last
    }

}
# bye"""

TIDY = """\
// top
universe nifty { NIFTY50_PIT }
universe mine {
    prices(a.csv),
    members("b c.csv")  # who
}

# about a
strategy a on nifty {  # tail
    int fast = 20
    float t  = -0.5

    signal x         @close[1] = sma(close, fast, center = false) * 2**-x[1] + (1 - y)  # trailing
    signal long_name           = close
    data e = esg.score known_at(publish_date + 1)
    entry long when not (x > 1) and
        x < 3
        execute_at price(next_open) add_upto 2
        times on_conflict_exit
    exit when x < 1 execute_at price(open)
    rule_when_holding (pnl, bars_held) {
        exit when -pnl > 0.1 execute_at price(open)
    }
    assume {
        cost 10 bps
        interest 6%
        # last
    }
}
# bye
"""


def test_layout():
    assert format_source(MESSY) == TIDY
    assert format_source(TIDY) == TIDY


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.stem)
def test_formatting_changes_nothing_that_matters(path):
    source = path.read_text(encoding="utf-8")
    rng = random.Random(path.stem)
    _, tokens = parse_tree(source)
    gaps = [" ", "  ", "\n", "\n\n\n", "\t", " # note\n", "\n  // note\n"]
    for text in (source, "".join(str(t) + rng.choice(gaps) for t in tokens)):
        once = format_source(text)
        assert _content(once) == _content(text)
        assert format_source(once) == once
        assert not re.search(r"[ \t]\n|\n\n\n|\t", once)


def test_empty_and_broken_files():
    assert format_source("") == ""
    assert format_source("# only a note\n\n\n") == "# only a note\n"
    with pytest.raises(ParseError):
        format_source("strategy a on b {")


def test_fmt_command(tmp_path, capsys):
    f = tmp_path / "a.nick"
    f.write_text(MESSY)
    assert main(["fmt", "--check", str(f)]) == 1
    assert f.read_text() == MESSY
    assert main(["fmt", str(f)]) == 0
    assert f.read_text() == TIDY
    assert main(["fmt", "--check", str(f)]) == 0
    f.write_text("strategy a on b {")
    assert main(["fmt", str(f)]) == 2
    assert f.read_text() == "strategy a on b {"
    assert "not changed" in capsys.readouterr().err
