import pytest

from nick import ast as A
from nick.avail import Avail, ExecEvent, Phase
from nick.diagnostics import Code
from nick.parser import ParseError, parse, parse_one

PRE = "universe u { U }\nstrategy t on u {\n"


def body(text: str) -> A.Strategy:
    return parse_one(PRE + text + "\n}\n")


SMA = """\
universe nifty { NIFTY50_PIT }

strategy sma_cross on nifty {
    int fast = 20
    float slow = 50

    signal fast_ma @close = sma(close, fast)
    signal slow_ma = sma(close, slow)   // trailing comment

    entry long when crosses_above(fast_ma, slow_ma) execute_at price(next_open)
    exit when crosses_below(fast_ma, slow_ma)
         execute_at price(next_open)
    allocate 10 stocks by inverse_volatility(rolling_std(returns(close, 1), 20)) best by volume
    assume { cost 0.1% cash earns 6% }
}
"""


def test_parses_full_strategy():
    s = parse_one(SMA)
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
        "Best",
        "Cost",
        "CashEarns",
    ]
    p = s.of_type(A.Param)
    assert p[0].type_name == "int" and p[1].type_name == "float"
    sig = s.of_type(A.Signal)[0]
    assert sig.declared == Avail.at(0, Phase.CLOSE)
    assert s.of_type(A.Signal)[1].declared is None
    rules = s.of_type(A.Rule)
    assert rules[0].action == "enter_long" and rules[0].event is ExecEvent.NEXT_OPEN
    assert rules[1].action == "exit"
    assert s.of_type(A.Cost)[0].fraction == pytest.approx(0.001)


def test_spans_point_at_source():
    s = parse_one(SMA)
    sig = s.of_type(A.Signal)[0]
    assert (sig.span.line, sig.span.col) == (7, 5)
    call = sig.expr
    assert isinstance(call, A.Call) and (call.span.line, call.span.col) == (7, 29)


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
    s = body(f"signal x = {src}")
    assert A.pretty(s.of_type(A.Signal)[0].expr) == expected


def test_binary_is_left_associative():
    e = body("signal x = a - b - c").of_type(A.Signal)[0].expr
    assert isinstance(e, A.Binary) and isinstance(e.left, A.Binary)


def test_annotation_with_lag():
    s = body("signal hh @close[1] = high[1]")
    assert s.of_type(A.Signal)[0].declared == Avail.at(-1, Phase.CLOSE)


def test_data_declaration():
    d = body("data eps = fundamentals.eps known_at(report_date + 2)").of_type(A.Data)[0]
    assert (d.source, d.field_name, d.known_at.column, d.known_at.lag_bars) == (
        "fundamentals",
        "eps",
        "report_date",
        2,
    )
    assert body("data e = esg.score").of_type(A.Data)[0].known_at is None


def test_cost_in_bps():
    assert body("assume { cost 10 bps }").of_type(A.Cost)[0].fraction == pytest.approx(0.001)


@pytest.mark.parametrize(
    "src,line,col,text",
    [
        (PRE + "entry long when close > 1", 3, 26, "unexpected end of file"),
        (
            PRE + "entry long when close > execute_at price(next_open)",
            3,
            25,
            "unexpected `execute_at`",
        ),
        (PRE + "signal s = close $ 2", 3, 18, "unexpected character `$`"),
        (PRE + "entry long when s execute_at tomorrow", 3, 30, "unexpected"),
        (PRE + "signal s @later = close\n}", 3, 11, "unknown availability `@later`"),
        (PRE + "signal s = f(n = 1, x)\n}", 3, 21, "positional argument after a keyword"),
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
        parse(PRE + "entry long when close > 1 execute_at")
    assert "execution event" in (ei.value.diagnostic.help or "")


def test_keywords_are_reserved():
    with pytest.raises(ParseError):
        parse(PRE + "signal entry = close")


def test_old_execute_at_spelling_points_to_new_one():
    with pytest.raises(ParseError) as ei:
        parse(PRE + "entry long when close > 1 execute at next_open\n}")
    d = ei.value.diagnostic
    assert "execute_at" in d.message and "execute_at price(next_open)" in (d.help or "")


def test_cost_parts():
    s = body("assume { cost brokerage 0.03% cost stt 0.1% on sell cost slippage 5 bps cost 0.01% }")
    got = [(c.name, c.side, round(c.fraction, 6)) for c in s.of_type(A.Cost)]
    assert got == [
        ("brokerage", "both", 0.0003),
        ("stt", "sell", 0.001),
        ("slippage", "both", 0.0005),
        ("total", "both", 0.0001),
    ]


@pytest.mark.parametrize("ev", ["next_open", "close"])
def test_bare_event_points_to_price_form(ev):
    with pytest.raises(ParseError) as ei:
        parse(PRE + f"entry long when close > 1 execute_at {ev}\n}}")
    d = ei.value.diagnostic
    assert "price(" in d.message and f"execute_at price({ev})" in (d.help or "")


def test_price_form_parses():
    from nick.avail import ExecEvent

    r = body("entry long when close > 1 execute_at price(next_close)").of_type(A.Rule)[0]
    assert r.event is ExecEvent.from_keyword("next_close")


def test_old_money_lines_show_the_new_block():
    with pytest.raises(ParseError) as ei:
        body(
            "allocate 5 stocks equally\nbest by close\ncost stt 0.1% on sell  # tax\nfill at most 5% of volume"
        )
    d = ei.value.diagnostic
    assert "`assume` block" in d.message and d.span.line == PRE.count("\n") + 3
    want = (
        "assume {\n    cost stt 0.1% on sell\n    fill at most 5% of volume\n    cash earns 6%\n}"
    )
    assert want in d.help
    with pytest.raises(ParseError) as ei:
        body("cost 1%\nassume { cash earns 5% }")
    assert "assume {\n    cash earns 5%\n    cost 1%\n}" in ei.value.diagnostic.help


def test_old_best_by_line():
    s = body("allocate 5 stocks equally\nbest by close")
    assert A.pretty(s.of_type(A.Best)[0].expr) == "close"
    with pytest.raises(ParseError) as ei:
        body("best by close\nallocate 5 stocks equally")
    assert "end of the `allocate` line" in ei.value.diagnostic.message


def test_one_assume_block():
    with pytest.raises(ParseError) as ei:
        body("assume { cost 1% }\nassume { cash earns 5% }")
    assert ei.value.diagnostic.code is Code.E104
