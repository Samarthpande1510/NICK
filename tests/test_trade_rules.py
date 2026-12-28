import pytest

from nick import ast as A
from nick.checker import check
from nick.diagnostics import Code
from nick.parser import ParseError, parse_one

BASE = (
    "signal s = close > sma(close, 20)\n"
    "entry long when s execute_at price(next_open)\n"
    "exit long when not s execute_at price(next_open)\n"
    "allocate 5 stocks equally {best}\n"
)


def strat(extra: str, best: str = "") -> A.Strategy:
    body = BASE.format(best=best) + extra
    return parse_one(f"universe u {{ NIFTY50_PIT }}\nstrategy t on u {{\n{body}\n}}\n")


def codes(extra: str, best: str = "") -> set[Code]:
    return {d.code for d in check(strat(extra, best)).errors}


def test_parse_trade_rules():
    s = strat("on conflict exit\nadd up to 3 times", "best by momentum(close, 20)")
    assert s.of_type(A.OnConflict)[0].winner == "exit"
    assert A.pretty(s.of_type(A.AddUpTo)[0].times) == "3"
    assert A.pretty(s.of_type(A.Best)[0].expr) == "momentum(close, 20)"
    assert strat("on conflict entry").of_type(A.OnConflict)[0].winner == "entry"


def test_on_conflict_right_after_a_cost():
    s = strat("assume { cost 0.1% }\non conflict exit")
    assert s.of_type(A.OnConflict)[0].winner == "exit"
    assert s.of_type(A.Cost)[0].side == "both"
    assert (
        strat("assume { cost stt 0.1% on sell }\non conflict entry").of_type(A.Cost)[0].side
        == "sell"
    )


def test_trade_rules_check_clean():
    assert not codes("on conflict exit\nadd up to 3 times", "best by momentum(close, 20)")


@pytest.mark.parametrize("n", ["0", "2.5", "close"])
def test_add_up_to_needs_a_whole_number(n):
    assert Code.E103 in codes(f"add up to {n} times")


@pytest.mark.parametrize(
    "extra",
    [
        "on conflict exit\non conflict entry",
        "add up to 2 times\nadd up to 3 times",
        "assume { cash earns 6% cash earns 5% }",
    ],
)
def test_declared_twice(extra):
    assert Code.E104 in codes(extra)


def test_best_by_is_checked_for_look_ahead():
    s = parse_one(
        "universe u { NIFTY50_PIT }\nstrategy t on u {\n"
        "entry long when close[1] > 1 execute_at price(close)\n"
        "allocate 5 stocks equally best by close\n}\n"
    )
    assert Code.E001 in {d.code for d in check(s).errors}


def test_best_by_must_be_a_number():
    assert Code.E102 in codes("", "best by close > 1")


def test_names_still_usable_as_signals():
    assert not codes("signal add = close\nsignal best = add\nsignal assume = best", "best by best")


LEAVING = "exit_when_leaving_universe execute_at price({})"


def leaving(lines, base="NIFTY50_PIT", extra=""):
    src = (
        f"universe u {{ {base} }}\nstrategy t on u {{\n{extra}\n"
        "entry long when close > 1 execute_at price(next_open)\n"
        f"{lines}\nallocate 5 stocks equally\n}}\n"
    )
    return parse_one(src)


@pytest.mark.parametrize("event", ["open", "close", "next_open", "next_close"])
def test_leaving_universe_is_accepted(event):
    r = check(leaving(LEAVING.format(event)))
    assert r.ok and not r.diagnostics


def test_leaving_universe_needs_a_time():
    with pytest.raises(ParseError) as e:
        leaving("exit_when_leaving_universe")
    assert "execute_at price(next_open)" in e.value.diagnostic.help


def test_rule_needs_a_time():
    with pytest.raises(ParseError) as e:
        parse_one(
            "universe u { NIFTY50_PIT } strategy s on u { entry long when close > open allocate 5 stocks equally }"
        )
    assert "this rule needs a trade time before `allocate`" in str(e.value)


def test_chained_comparison():
    with pytest.raises(ParseError) as e:
        parse_one("universe u { NIFTY50_PIT } strategy s on u { signal a = 1 < close < 5 }")
    assert "between(x, low, high)" in e.value.diagnostic.render()


def test_leaving_universe_twice():
    two = LEAVING.format("open") + "\n" + LEAVING.format("close")
    assert [d.code for d in check(leaving(two)).errors] == [Code.E104]


def test_leaving_todays_list_never_fires():
    s = leaving(LEAVING.format("open"), "NIFTY50", "allow survivorship")
    assert Code.W002 in [d.code for d in check(s).diagnostics]
