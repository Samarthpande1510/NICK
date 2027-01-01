import numpy as np
import pytest

from nick import ast as A
from nick.checker import check
from nick.diagnostics import Code
from nick.engine import Backtest
from nick.format import format_source
from nick.oracle import perturb
from nick.panel import Action, random_panel
from nick.parser import ParseError, parse_one
from test_engine import ALWAYS, panel, run, strat

NAN = float("nan")


def bars(opens, highs, lows, closes, **kw):
    p = panel(opens, closes, **kw)
    p.fields["high"] = np.array(highs, dtype=float).reshape(p.T, -1)
    p.fields["low"] = np.array(lows, dtype=float).reshape(p.T, -1)
    return p


def rule(limit, side="long", at="next_open", when="close > 0"):
    return f"entry {side} when {when} execute_at price({at}, limit = {limit})\n"


@pytest.mark.parametrize(
    "open_, low, fills",
    [(10, 9.5, None), (10, 9, 9), (10, 8, 9), (8.5, 8, 8.5), (NAN, 8, 9)],
)
def test_a_buy_waits_for_its_price_or_better(open_, low, fills):
    p = bars([10, open_], [10, 11], [10, low], [10, 10])
    r = run(rule("close * 0.9"), p)
    assert [t.entry_price for t in r.trades] == ([fills] if fills else [])
    missed = any("1 of 1 orders with a limit" in n for n in r.notes)
    assert missed is (fills is None)


@pytest.mark.parametrize("open_, high, fills", [(10, 10.5, None), (10, 12, 11), (11.5, 12, 11.5)])
def test_a_short_sale_waits_for_its_price_or_better(open_, high, fills):
    p = bars([10, open_], [10, high], [10, 9], [10, 10])
    r = run(rule("close * 1.1", "short"), p)
    assert [t.entry_price for t in r.trades] == ([pytest.approx(fills)] if fills else [])


def test_at_the_close_only_the_closing_price_counts():
    p = bars([10, 10], [10, 10], [10, 8], [10, 9.5])
    assert not run(rule("close[1] * 0.9", at="close", when="close[1] > 0"), p).trades
    assert run(rule("close[1] * 0.96", at="close", when="close[1] > 0"), p).trades


def test_the_order_is_gone_the_next_day():
    p = bars([10, 10, 10], [10, 10, 10], [10, 10, 5], [10, 10, 10])
    assert not run(
        rule("close * 0.9", when="close[1] != close[1] or bars_since(close > 0) > 5"), p
    ).trades
    p = bars([20, 10, 10], [20, 10, 10], [20, 10, 5], [20, 10, 10])
    assert not run(rule("close * 0.4", when="close > 15"), p).trades


def test_a_sale_at_a_target_above_the_price_paid():
    p = bars([10, 10, 10, 10], [10, 10, 10.5, 12], [10] * 4, [10] * 4)
    body = ALWAYS.replace("close[1]", "close").replace("\n", " on_conflict_exit\n") + (
        "exit when bars_held >= 0 execute_at price(next_open, limit = entry_price * 1.1)"
    )
    t = run(body, p).trades[0]
    assert t.exit_price == pytest.approx(11) and t.exit_date == p.dates[3]


def test_stocks_are_picked_before_anyone_knows_which_orders_fill():
    p = bars([[10, 10]] * 2, [[10, 10]] * 2, [[10, 10], [10, 5]], [[10, 10]] * 2)
    p.fields["volume"] = np.array([[2.0, 1.0], [2.0, 1.0]])
    r = run(rule("close * 0.9"), p, best="best by volume")
    assert not r.trades


def test_money_from_a_sale_later_that_day_cannot_pay_for_a_buy():
    # on day 2 S0 is worth 950 and there is 500 in cash; it is sold at 20 during the day
    p = bars(
        [[10, 10], [10, 10], [19, 10]],
        [[10, 10], [10, 10], [20, 10]],
        [[10, 10], [10, 10], [19, 5]],
        [[10, 10], [10, 10], [19, 10]],
    )
    p.fields["volume"] = np.array([[2.0, 1.0], [1.0, 2.0], [1.0, 1.0]])
    body = (
        "entry long when volume > 1.5 execute_at price(next_open, limit = close)\n"
        "exit when bars_held >= 0 execute_at price(next_open, limit = entry_price * 2)"
    )
    first, second = Backtest(strat(body, 2, "best by volume"), p, capital=1000).run().trades
    assert (first.symbol, first.exit_price) == ("S0", 20)
    assert (second.symbol, second.shares) == ("S1", 50)


def test_the_number_of_shares_is_set_by_the_limit():
    p = bars([10, 5], [10, 5], [10, 5], [10, 5])
    r = run(rule("close"), p)
    assert r.trades[0].entry_price == 5 and r.trades[0].shares == 100


def test_a_limit_follows_a_split():
    p = bars([10, 5], [10, 5], [10, 4.4], [10, 5], actions=[Action(0, 1, 2.0)])
    assert run(rule("close * 0.9"), p).trades[0].entry_price == 4.5


def test_a_missing_limit_sends_no_order():
    p = bars([10, 10], [10, 10], [10, 1], [10, 10])
    r = run(rule("close[5]"), p)
    assert not r.trades and not r.notes


def codes(rules):
    s = parse_one(f"universe u {{ NIFTY50_PIT }}\nstrategy t on u {{\n{rules}\n}}")
    return [d.code for d in check(s).errors]


def test_when_a_limit_is_known():
    assert codes(rule("close")) == []
    assert codes(rule("open", at="close", when="open > 0")) == []
    assert codes(rule("open", at="open", when="close[1] > 0")) == [Code.E001]
    assert codes(rule("low[-1]")) == [Code.E002]
    assert codes(rule("mean(close)")) == [Code.E003]
    assert codes(rule("close > 1")) == [Code.E102]


def test_a_fill_during_the_day_is_known_by_the_close():
    entry = rule("close[1]", at="open", when="close[1] > 0")
    leave = "exit when open > entry_price execute_at price({})"
    assert codes(entry + leave.format("close")) == []
    assert codes(entry + leave.format("open")) == [Code.E001]


def test_holding_list_counts_names_in_the_limit():
    body = "rule_when_holding (entry_price) {{ exit when close > 1 execute_at price(next_open{}) }}"
    s = "universe u {{ NIFTY50_PIT }}\nstrategy t on u {{\n" + ALWAYS + body + "\n}}"
    listed = parse_one(
        s.replace("{{", "{").replace("}}", "}").replace("{}", ", limit = entry_price")
    )
    assert not [d for d in check(listed).diagnostics if d.code is Code.W002]


def test_layout_and_names():
    src = (
        "universe u { NIFTY50_PIT }\n\nstrategy t on u {\n    float limit = 0.9\n    signal of = close\n"
        "    entry long when of > 1 execute_at price(next_open, limit = of * limit)\n}\n"
    )
    assert format_source(src) == src
    r = parse_one(src).of_type(A.Rule)[0]
    assert A.pretty(r.limit) == "of * limit"


def test_a_limit_in_the_wrong_place_is_explained():
    with pytest.raises(ParseError, match="inside"):
        parse_one("universe u { X }\nstrategy t on u { entry long when a execute_at limit(close) }")


def test_trades_up_to_a_day_do_not_depend_on_later_prices():
    body = (
        rule("close * 0.99", when="returns(close, 1) > 0").rstrip()
        + " on_conflict_exit\n"
        + "exit when pnl < 0 execute_at price(next_open, limit = entry_price * 1.01)\n"
        "exit when bars_held > 3 execute_at price(close)\n"
    )
    rng = np.random.default_rng(3)
    p = random_panel(rng, T=60, S=4, gaps=0.02)
    s = strat(body, 2, "best by volume")
    whole = Backtest(s, p).run()
    assert len(whole.trades) > 10
    from nick.avail import ExecEvent

    for t in range(5, 55, 7):
        q = perturb(p, t, ExecEvent.NEXT_OPEN, rng)
        other = Backtest(s, q).run()
        assert np.array_equal(whole.equity[: t + 1], other.equity[: t + 1])


@pytest.mark.parametrize("wrong", ["price(next_open) limit close", "price(next_open, close)"])
def test_other_ways_to_write_a_limit_are_explained(wrong):
    with pytest.raises(ParseError, match="limit"):
        parse_one(
            f"universe u {{ X }}\nstrategy t on u {{ entry long when open > 1 execute_at {wrong} }}"
        )
