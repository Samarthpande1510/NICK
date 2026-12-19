import pytest

from nick import ast as A
from nick.avail import Avail, ExecEvent, Phase
from nick.parser import ParseError, parse

SMA = """\
strategy sma_cross
universe NIFTY50_PIT
params fast = 20, slow: int = 50

signal fast_ma @close = sma(close, fast)
signal slow_ma = sma(close, slow)   // trailing comment

entry long when crosses_above(fast_ma, slow_ma) execute at next_open
exit when crosses_below(fast_ma, slow_ma)
     execute at next_open
size inverse_vol(rolling_std(returns(close, 1), 20), max_positions = 10)
cost 0.1%
"""


def test_parses_full_strategy():
    s = parse(SMA)
    assert s.name == "sma_cross"
    assert [type(d).__name__ for d in s.decls] == [
        "Universe",
        "Param",
        "Param",
        "Signal",
        "Signal",
        "Rule",
        "Rule",
        "Size",
        "Cost",
    ]
    p = s.of_type(A.Param)
    assert p[1].type_name == "int" and p[0].type_name is None
    sig = s.of_type(A.Signal)[0]
    assert sig.declared == Avail.at(0, Phase.CLOSE)
    assert s.of_type(A.Signal)[1].declared is None
    rules = s.of_type(A.Rule)
    assert rules[0].action == "enter_long" and rules[0].event is ExecEvent.NEXT_OPEN
    assert rules[1].action == "exit"
    assert s.of_type(A.Cost)[0].fraction == pytest.approx(0.001)


def test_spans_point_at_source():
    s = parse(SMA)
    sig = s.of_type(A.Signal)[0]
    assert (sig.span.line, sig.span.col) == (5, 1)
    call = sig.expr
    assert isinstance(call, A.Call) and (call.span.line, call.span.col) == (5, 25)


@pytest.mark.parametrize(
    "src,expected",
    [
        ("a + b * c", "a + b * c"),
        ("(a + b) * c", "(a + b) * c"),
        ("a - b - c", "a - b - c"),
        ("not a > b and c < d or e == f", "not (a > b) and c < d or e == f"),
        ("-x[1]", "-x[1]"),
        ("x[1][2]", "x[1][2]"),
        ("f(x, n = 3)", "f(x, n=3)"),
        (
            'resample(close, "W", "last", align = "end")',
            'resample(close, "W", "last", align="end")',
        ),
        ("if(a > b, 1, 2)", "if(a > b, 1, 2)"),
    ],
)
def test_expression_precedence(src, expected):
    s = parse(f"strategy t\nuniverse U\nsignal x = {src}\n")
    assert A.pretty(s.of_type(A.Signal)[0].expr) == expected


def test_binary_is_left_associative():
    e = parse("strategy t\nsignal x = a - b - c").of_type(A.Signal)[0].expr
    assert isinstance(e, A.Binary) and isinstance(e.left, A.Binary)


def test_annotation_with_lag():
    s = parse("strategy t\nsignal hh @close[1] = high[1]")
    assert s.of_type(A.Signal)[0].declared == Avail.at(-1, Phase.CLOSE)


def test_data_declaration():
    d = parse("strategy t\ndata eps = fundamentals.eps known_at(report_date + 2)").of_type(A.Data)[
        0
    ]
    assert (d.source, d.field_name, d.known_at.column, d.known_at.lag_bars) == (
        "fundamentals",
        "eps",
        "report_date",
        2,
    )
    assert parse("strategy t\ndata e = esg.score").of_type(A.Data)[0].known_at is None


def test_cost_in_bps():
    assert parse("strategy t\ncost 10 bps").of_type(A.Cost)[0].fraction == pytest.approx(0.001)


@pytest.mark.parametrize(
    "src,line,col,text",
    [
        ("strategy t\nentry long when close > 1", 2, 26, "unexpected end of file"),
        ("strategy t\nentry long when close > execute at next_open", 2, 25, "unexpected `execute`"),
        ("strategy t\nsignal s = close $ 2", 2, 18, "unexpected character `$`"),
        ("strategy t\nentry long when s execute at tomorrow", 2, 30, "unexpected"),
        ("strategy t\nsignal s @later = close", 2, 11, "unknown availability `@later`"),
        ("strategy t\nsignal s = f(n = 1, x)", 2, 21, "positional argument after a keyword"),
    ],
)
def test_syntax_errors_have_positions(src, line, col, text):
    with pytest.raises(ParseError) as ei:
        parse(src)
    d = ei.value.diagnostic
    assert text in d.message
    assert (d.span.line, d.span.col) == (line, col)


def test_error_lists_what_was_expected():
    with pytest.raises(ParseError) as ei:
        parse("strategy t\nentry long when close > 1 execute at")
    assert "execution event" in (ei.value.diagnostic.help or "")


def test_keywords_are_reserved():
    with pytest.raises(ParseError):
        parse("strategy t\nsignal entry = close")
