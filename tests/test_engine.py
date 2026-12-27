from datetime import date, timedelta

import numpy as np
import pytest

from nick.engine import Backtest
from nick.panel import Action, Panel
from nick.parser import parse_one


def panel(opens, closes, symbols=None, actions=()):
    o = np.array(opens, dtype=float).reshape(len(opens), -1)
    c = np.array(closes, dtype=float).reshape(len(closes), -1)
    T, S = c.shape
    syms = symbols or [f"S{j}" for j in range(S)]
    dates = [date(2024, 1, 1) + timedelta(days=i) for i in range(T)]
    fields = {"open": o, "close": c, "high": np.maximum(o, c), "low": np.minimum(o, c)}
    fields["volume"] = np.ones((T, S))
    fields["vwap"] = c.copy()
    return Panel(dates, syms, fields, np.ones((T, S), dtype=bool), {}, list(actions))


def strat(body, n=1):
    return parse_one(
        f"universe u {{ NIFTY50_PIT }}\nstrategy t on u {{\n{body}\nallocate {n} stocks equally\n}}\n"
    )


def run(body, p, n=1, capital=1000.0):
    return Backtest(strat(body, n), p, capital=capital).run()


ALWAYS = "entry long when close[1] > 0 execute_at price(next_open)\n"
TRIP = (
    "entry long when close < 15 execute_at price(next_open)\n"
    "exit when close >= 15 execute_at price(next_open)\n"
)


def test_buy_and_hold_tracks_the_price():
    p = panel([10, 10, 11, 12, 13], [10, 10, 12, 12, 14])
    r = run("entry long when close > 0 execute_at price(next_open)", p)
    assert r.equity[0] == pytest.approx(1000)
    assert r.equity[-1] == pytest.approx(1000 * 14 / 10)
    assert len(r.trades) == 1 and r.trades[0].entry_price == 10


def test_exit_records_profit():
    p = panel([10, 10, 20, 20], [10, 10, 20, 20])
    body = "entry long when close < 15 execute_at price(next_open)\nexit when close >= 15 execute_at price(next_open)"
    r = run(body, p)
    t = r.trades[0]
    assert (t.entry_price, t.exit_price) == (10, 20)
    assert t.pnl == pytest.approx(1.0)
    assert r.equity[-1] == pytest.approx(2000)


def test_costs_are_charged_on_both_sides():
    p = panel([10, 10, 20, 20], [10, 10, 20, 20])
    r = run(TRIP + "cost 1%", p)
    assert r.ok
    assert r.trades[0].shares == 99
    assert r.costs_paid == pytest.approx(990 * 0.01 + 1980 * 0.01)
    assert r.equity[-1] == pytest.approx(1000 - 990 * 1.01 + 1980 * 0.99)


def test_cost_parts_by_side():
    p = panel([10, 10, 20, 20], [10, 10, 20, 20])
    sell = run(TRIP + "cost stt 1% on sell", p)
    buy = run(TRIP + "cost x 1% on buy", p)
    assert sell.costs_paid == pytest.approx(20)
    assert buy.costs_paid == pytest.approx(9.9)


def test_split_keeps_equity_continuous():
    p = panel([10, 10, 5, 5], [10, 10, 5, 5], actions=[Action(0, 2, 2.0)])
    r = run("entry long when close > 0 execute_at price(next_open)", p)
    assert r.equity[-1] == pytest.approx(1000)


def test_only_whole_shares_are_bought():
    p = panel([30, 30, 30], [30, 30, 33])
    r = run("entry long when close > 0 execute_at price(next_open)", p)
    assert r.trades[0].shares == 33
    assert r.equity[-1] == pytest.approx(10 + 33 * 33)


def test_a_share_too_expensive_is_skipped():
    p = panel([600] * 3, [600] * 3)
    r = run("entry long when close > 0 execute_at price(next_open)", p, n=2)
    assert not r.trades and r.equity[-1] == 1000
    assert any("less than one share" in n for n in r.notes)


def test_dividends_are_paid_in_cash():
    p = panel([10, 10, 9, 9], [10, 10, 9, 9], actions=[Action(0, 2, 10 / 9, 1.0)])
    b = Backtest(strat("entry long when close > 0 execute_at price(next_open)"), p, capital=1000)
    r = b.run()
    assert b.pos[0].shares == 100 and b.cash == pytest.approx(100)
    assert r.equity.tolist() == pytest.approx([1000] * 4)


def test_a_leftover_part_of_a_share_after_a_split_is_paid_in_cash():
    p = panel([30, 30, 20, 20], [30, 30, 20, 20], actions=[Action(0, 2, 1.5)])
    b = Backtest(strat("entry long when close > 0 execute_at price(next_open)"), p, capital=1000)
    r = b.run()
    assert b.pos[0].shares == 49 and b.cash == pytest.approx(20)
    assert r.equity.tolist() == pytest.approx([1000] * 4)


def test_a_short_pays_the_dividend():
    p = panel([10, 10, 9, 9], [10, 10, 9, 9], actions=[Action(0, 2, 10 / 9, 1.0)])
    r = run("entry short when close > 0 execute_at price(next_open)", p)
    assert r.equity.tolist() == pytest.approx([1000] * 4)


NAN = float("nan")


def test_a_sale_waits_for_the_next_price():
    p = panel([10, 10, 10, NAN, NAN, 8, 9], [10, 10, 20, NAN, NAN, 8, 9])
    body = (
        "entry long when close < 15 and close > 9.5 execute_at price(next_open)\n"
        "exit when close >= 15 execute_at price(next_open)"
    )
    r = run(body, p)
    t = r.trades[0]
    assert (t.exit_date, t.exit_price) == (p.dates[5], 8)
    assert any("waited" in n and "S0 2024-01-04" in n for n in r.notes)


def test_a_buy_without_a_price_is_dropped():
    p = panel([10, 10, NAN, 10, 10], [10, 20, NAN, 10, 10])
    r = run("entry long when close > 15 execute_at price(next_open)", p)
    assert not r.trades
    assert any("1 buy(s) dropped" in n for n in r.notes)


def test_leaving_the_universe_sells():
    p = panel([10] * 6, [10] * 6)
    p.member[3:] = False
    body = "entry long when close > 0 execute_at price(next_open)\n"
    assert run(body, p).trades[0].exit_date is None
    r = run(body + "exit_when_leaving_universe execute_at price(next_open)", p)
    assert r.ok and [t.exit_date for t in r.trades] == [p.dates[4]]
    r = run(body + "exit_when_leaving_universe execute_at price(open)", p)
    assert r.trades[0].exit_date == p.dates[3]


def test_same_day_entry_and_exit_is_a_conflict():
    p = panel([10] * 4, [10] * 4)
    body = "entry long when close > 0 execute_at price(next_open)\nexit when close > 0 execute_at price(next_open)"
    r = run(body, p)
    assert not r.ok and len(r.conflicts) >= 1
    assert run(body + "\non conflict exit", p).ok
    r = run(body + "\non conflict entry", p)
    assert r.ok and len(r.trades) == 1


def test_best_by_picks_the_highest():
    p = panel([[10, 10, 10]] * 3, [[10, 30, 20]] * 3)
    r = run(ALWAYS + "best by close", p, n=1)
    assert [t.symbol for t in r.trades] == ["S1"]
    r = run(ALWAYS, p, n=1)
    assert [t.symbol for t in r.trades] == ["S0"]
    assert any("picked by name" in n for n in r.notes)


def test_repeat_entries_need_add_up_to():
    p = panel([10] * 5, [10] * 5)
    r = run(ALWAYS, p, n=4)
    assert len(r.trades) == 1 and r.trades[0].shares == pytest.approx(25)
    r = run(ALWAYS + "add up to 2 times", p, n=4)
    assert r.trades[0].shares == pytest.approx(75)


def test_stop_loss_with_entry_price():
    p = panel([10, 10, 10, 9, 9, 9], [10, 10, 9.4, 9, 9, 9])
    body = (
        "entry long when close[1] > 0 and bars_since(close > 0) < 1 execute_at price(next_open)\n"
        "rule_when_holding (entry_price) {\n"
        "  exit long when close < 0.95 * entry_price execute_at price(next_open)\n}"
    )
    r = run(body, p)
    t = r.trades[0]
    assert t.exit_price == 9 and t.pnl == pytest.approx(-0.1)


def test_bars_held_exit():
    p = panel([10] * 8, [10] * 8)
    body = "entry long when close > 0 execute_at price(next_open)\nexit when bars_held >= 2 execute_at price(next_close)\non conflict exit"
    r = run(body, p)
    assert r.trades[0].exit_date is not None


def test_short_profits_when_price_falls():
    p = panel([10, 10, 5, 5], [10, 10, 5, 5])
    r = run("entry short when close > 0 execute_at price(next_open)", p)
    assert r.equity[-1] == pytest.approx(1500)


def test_weights_split_money():
    p = panel([[10, 10]] * 3, [[10, 10]] * 3)
    body = ALWAYS.replace("execute_at", "execute_at")
    s = parse_one(
        "universe u { NIFTY50_PIT }\nstrategy t on u {\n"
        + body
        + "allocate 2 stocks by if(close > 0, 1, 0) + if(open > 0, 0, 0) + 1 * 0 + 1\n}\n"
    )
    r = Backtest(s, p, capital=1000).run()
    assert [round(t.shares, 6) for t in r.trades] == [50, 50]


def test_metrics_are_reported():
    p = panel([10, 10, 11, 12, 11, 13], [10, 10, 11, 12, 11, 13])
    m = run("entry long when close > 0 execute_at price(next_open)", p).metrics()
    assert m["total_return"] == pytest.approx(0.3)
    assert m["max_drawdown"] < 0


CLEAN = sorted(
    __import__("pathlib")
    .Path(__file__)
    .resolve()
    .parent.parent.joinpath("corpus/clean")
    .glob("*.nick")
)


@pytest.mark.parametrize("path", CLEAN, ids=lambda p: p.stem)
def test_changing_the_future_never_changes_the_past(path):
    from nick.panel import random_panel

    s = parse_one(path.read_text())
    p = random_panel(np.random.default_rng(11), T=120, S=6)
    k = 70
    base = Backtest(s, p).run()
    q = p.copy()
    rng = np.random.default_rng(5)
    for arr in q.fields.values():
        arr[k + 1 :] *= rng.uniform(0.5, 1.5, size=arr[k + 1 :].shape)
    q.member[k + 1 :] = rng.random(q.member[k + 1 :].shape) > 0.5
    other = Backtest(s, q).run()
    assert np.array_equal(base.equity[: k + 1], other.equity[: k + 1])
    assert decided_by(base, p.dates[k]) == decided_by(other, p.dates[k])


def decided_by(result, day):
    entries = [(t.symbol, t.entry_date) for t in result.trades if t.entry_date <= day]
    exits = [(t.symbol, t.exit_date) for t in result.trades if t.exit_date and t.exit_date <= day]
    return entries, exits


def test_the_future_test_catches_a_leaky_strategy():
    from nick.panel import random_panel

    s = strat(
        "signal up = future(close, 3) > close\n"
        "entry long when up execute_at price(next_open)\n"
        "exit when not up execute_at price(next_open)",
        n=6,
    )
    p = random_panel(np.random.default_rng(11), T=120, S=6)
    k = 70
    base = Backtest(s, p).run()
    q = p.copy()
    rng = np.random.default_rng(5)
    for arr in q.fields.values():
        arr[k + 1 :] *= rng.uniform(0.5, 1.5, size=arr[k + 1 :].shape)
    assert decided_by(base, p.dates[k]) != decided_by(Backtest(s, q).run(), p.dates[k])
