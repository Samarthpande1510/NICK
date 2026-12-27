import pytest

from nick import ast as A
from nick.checker import check
from nick.diagnostics import Code, Severity
from nick.parser import ParseError, parse_one

ENTRY = "signal s = close > sma(close, 20)\nentry long when s execute_at price(next_open)\n"
END = "allocate 5 stocks equally\n}\n"


def src(body: str) -> str:
    return f"universe u {{ NIFTY50_PIT }}\nstrategy t on u {{\n{ENTRY}{body}\n{END}"


def result(body: str):
    return check(parse_one(src(body)))


def test_block_rules_are_exit_rules_marked_as_holding():
    s = parse_one(
        src(
            "rule_when_holding (entry_price) {\n"
            "  exit long when close < 0.95 * entry_price execute_at price(next_open)\n"
            "  exit when bars_held >= 20 execute_at price(next_open)\n}"
        )
    )
    rules = [r for r in s.of_type(A.Rule) if r.in_holding]
    assert [r.action for r in rules] == ["exit_long", "exit"]
    assert all(r.holding == ("entry_price",) for r in rules)


def test_block_without_list():
    s = parse_one(src("rule_when_holding {\n exit when pnl > 0.1 execute_at price(next_open)\n}"))
    r = next(r for r in s.of_type(A.Rule) if r.in_holding)
    assert r.holding is None


def test_entry_inside_block_is_a_syntax_error():
    with pytest.raises(ParseError):
        parse_one(src("rule_when_holding {\n entry long when s execute_at price(next_open)\n}"))


@pytest.mark.parametrize("name", ["entry_price", "bars_held", "pnl"])
def test_position_values_work_in_plain_exit_rules(name):
    assert result(f"exit when {name} > 1 execute_at price(next_open)").ok


@pytest.mark.parametrize(
    "body",
    [
        "signal p = entry_price\nexit when p > 1 execute_at price(next_open)",
        "entry long when bars_held > 1 execute_at price(next_open)",
    ],
)
def test_position_values_outside_exits_are_errors(body):
    errs = result(body).errors
    assert any(d.code is Code.E100 and "only exists once you own" in d.message for d in errs)


def test_unlisted_value_is_an_error_and_unused_is_a_warning():
    r = result(
        "rule_when_holding (entry_price, pnl) {\n"
        "  exit when bars_held > 3 execute_at price(next_open)\n}"
    )
    assert any(d.code is Code.E105 and "bars_held" in d.message for d in r.errors)
    warns = [d for d in r.diagnostics if d.severity is Severity.WARNING]
    assert {"entry_price", "pnl"} <= {
        w for d in warns for w in ("entry_price", "pnl") if w in d.message
    }


def test_pnl_at_the_same_close_is_look_ahead():
    r = result("exit when pnl > 0.1 execute_at price(close)")
    assert any(d.code is Code.E001 for d in r.errors)


def test_entry_price_filled_at_close_cannot_trade_at_that_close():
    r = check(
        parse_one(
            "universe u { NIFTY50_PIT }\nstrategy t on u {\n"
            "entry long when close[1] > 1 execute_at price(close)\n"
            "exit when close[1] < entry_price execute_at price(close)\n" + END
        )
    )
    assert any(d.code is Code.E001 for d in r.errors)


def test_position_names_cannot_be_redefined():
    r = result("signal pnl = close\nexit when pnl > 1 execute_at price(next_open)")
    assert any(d.code is Code.E104 for d in r.errors)
