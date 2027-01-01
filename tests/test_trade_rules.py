import pytest

from nick import ast as A
from nick.checker import check
from nick.diagnostics import Code
from nick.parser import ParseError, parse_one

BASE = (
    "signal s = close > sma(close, 20)\n"
    "entry long when s execute_at price(next_open) {entry}\n"
    "exit long when not s execute_at price(next_open)\n"
    "allocate 5 stocks equally {best}\n"
)


def strat(extra: str = "", best: str = "", entry: str = "") -> A.Strategy:
    body = BASE.format(best=best, entry=entry) + extra
    return parse_one(f"universe u {{ NIFTY50_PIT }}\nstrategy t on u {{\n{body}\n}}\n")


def codes(extra: str = "", best: str = "", entry: str = "") -> set[Code]:
    return {d.code for d in check(strat(extra, best, entry)).errors}


def test_parse_trade_rules():
    s = strat("", "best by momentum(close, 20)", "add_upto 3 times on_conflict_exit")
    rule = s.of_type(A.Rule)[0]
    assert rule.winner == "exit" and A.pretty(rule.adds) == "3"
    assert A.pretty(s.of_type(A.Best)[0].expr) == "momentum(close, 20)"
    rule = strat(entry="on_conflict_entry add_upto 1 times").of_type(A.Rule)[0]
    assert rule.winner == "entry" and A.pretty(rule.adds) == "1"


def test_trade_rules_check_clean():
    assert not codes("", "best by momentum(close, 20)", "on_conflict_exit\n  add_upto 3 times")


@pytest.mark.parametrize("n", ["0", "2.5", "close"])
def test_add_upto_needs_a_whole_number(n):
    assert Code.E103 in codes(entry=f"add_upto {n} times")


def test_declared_twice():
    assert Code.E104 in codes("assume { interest 6% interest 5% }")


@pytest.mark.parametrize(
    "entry", ["on_conflict_exit on_conflict_entry", "add_upto 2 times add_upto 3 times"]
)
def test_an_entry_says_each_thing_once(entry):
    with pytest.raises(ParseError) as e:
        strat(entry=entry)
    assert e.value.diagnostic.code is Code.E104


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
