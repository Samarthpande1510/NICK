from datetime import timedelta

import numpy as np
import pytest

from nick.checker import check
from nick.diagnostics import Code
from nick.engine import QUIET_DAYS
from nick.panel import Action, Ending
from nick.parser import parse_one
from test_engine import ALWAYS, TRIP, panel, run

BUY = "entry long when close > 0 execute_at price(next_open)\n"


def flat(n=30, px=10.0, volume=100.0, stocks=1, **kw):
    p = panel([[px] * stocks] * n, [[px] * stocks] * n, **kw)
    p.fields["volume"][:] = volume
    return p


def test_buy_is_capped_by_usual_volume():
    p = flat()
    r = run(BUY + "assume { fill at most 5% of volume }", p)
    assert r.trades[0].shares == 5
    assert any("cut down" in n for n in r.notes)


def test_volume_limit_only_uses_days_before_the_fill():
    a, b = flat(), flat()
    b.fields["volume"][1:] = 10_000
    body = BUY + "assume { fill at most 5% of volume }"
    assert run(body, a).trades[0].shares == run(body, b).trades[0].shares == 5


def test_volume_is_counted_in_todays_shares():
    p = flat(n=8, actions=[Action(0, 5, 2.0)])
    p.fields["open"][5:] = p.fields["close"][5:] = 5
    p.fields["volume"][5:] = 200
    r = run(
        "entry long when close < 6 execute_at price(next_open)\nassume { fill at most 5% of volume }",
        p,
    )
    assert r.trades[0].entry_date == p.dates[6]
    assert r.trades[0].shares == 10


def test_big_sale_is_spread_over_days():
    n = 12
    px = [10.0] * 5 + [20.0] * (n - 5)
    p = panel(px, px)
    p.fields["volume"][:4] = 1000
    p.fields["volume"][4:] = 10
    r = run(TRIP + "assume { fill at most 10% of volume }", p, capital=1000)
    t = r.trades[0]
    assert t.shares == 100
    assert t.exit_date > p.dates[6]
    assert t.exit_price == 20 and t.pnl == pytest.approx(1)
    assert r.equity[-1] == pytest.approx(2000)
    assert any("more than one day" in x for x in r.notes)


def test_impact_grows_with_the_square_root_of_size():
    small = run(BUY + "assume { cost impact 1% at 1% of volume }", flat(volume=10_000))
    big = run(BUY + "assume { cost impact 1% at 1% of volume }", flat(volume=2_500))
    q = small.trades[0].shares
    assert small.costs_paid == pytest.approx(q * 10 * 0.01 * (q / 10_000 / 0.01) ** 0.5)
    q = big.trades[0].shares
    assert big.costs_paid == pytest.approx(q * 10 * 0.01 * (q / 2_500 / 0.01) ** 0.5)
    assert big.costs_paid > 1.8 * small.costs_paid


def test_impact_never_spends_more_than_the_cash():
    r = run(BUY + "assume { cost impact 20% at 1% of volume }", flat(volume=200))
    q = r.trades[0].shares
    assert 0 < q * 10 + r.costs_paid <= 1000


def test_cash_earns_interest_by_calendar_day():
    p = flat(n=366)
    r = run("entry long when close > 99 execute_at price(next_open)\nassume { cash earns 6% }", p)
    assert r.equity[-1] == pytest.approx(1000 * (1 + 0.06 / 365) ** 365)
    assert r.interest == pytest.approx(r.equity[-1] - 1000)
    p.dates[1:] = [d + timedelta(days=2) for d in p.dates[1:]]
    r2 = run("entry long when close > 99 execute_at price(next_open)\nassume { cash earns 6% }", p)
    assert r2.equity[1] == pytest.approx(1000 * (1 + 0.06 * 3 / 365))


def test_short_costs_and_no_interest_on_short_money():
    p = flat(n=4)
    body = "entry short when close > 0 execute_at price(next_open)\n"
    r = run(body + "assume { short costs 7.3% cash earns 7.3% }", p)
    assert r.trades[0].shares == 100
    day = 0.073 / 365
    assert r.borrow_paid == pytest.approx(2 * 1000 * day)
    assert r.interest == pytest.approx(3 * 1000 * day, rel=1e-3)
    assert any("free" in n for n in run(body, p).notes)
    assert not any("free" in n for n in r.notes)


def test_merger_swaps_the_shares():
    p = flat(n=8, stocks=2, symbols=["OLD", "NEW"])
    p.fields["open"][:, 1] = p.fields["close"][:, 1] = 4
    for f in p.fields.values():
        f[4:, 0] = np.nan
    p.endings = [Ending(0, 4, into=1, ratio=2.505)]
    body = "entry long when close > 5 execute_at price(next_open)\nexit when bars_held >= 5 execute_at price(next_open)"
    r = run(body, p)
    t = r.trades[0]
    assert t.symbol == "OLD>NEW"
    assert t.shares == 250 and t.exit_date == p.dates[7]
    assert r.equity[-1] == pytest.approx(250.5 * 4)


def test_merger_into_a_stock_already_held():
    p = flat(n=6, stocks=2, symbols=["OLD", "NEW"])
    for f in p.fields.values():
        f[4:, 0] = np.nan
    p.endings = [Ending(0, 4, into=1, ratio=1.0)]
    r = run(BUY, p, n=2)
    assert r.equity[-1] == pytest.approx(1000)
    assert [t.shares for t in r.trades] == [50, 100]
    assert r.trades[0].exit_date == p.dates[4] and r.trades[1].exit_date is None


@pytest.mark.parametrize(
    "ending, line, left",
    [
        (Ending(0, 3), "", 1000),
        (Ending(0, 3), "assume { delisting loses 30% }", 700),
        (Ending(0, 3, cash=0.0), "", 0),
        (Ending(0, 3, cash=2.0), "assume { delisting loses 30% }", 200),
    ],
)
def test_delisting(ending, line, left):
    p = flat(n=6)
    for f in p.fields.values():
        f[3:] = np.nan
    p.endings = [ending]
    r = run(BUY + line, p)
    assert r.trades[0].exit_date == p.dates[3]
    assert r.equity[-1] == pytest.approx(left)


def test_stock_with_no_price_for_long_is_closed():
    n = QUIET_DAYS + 10
    p = flat(n=n)
    for f in p.fields.values():
        f[4:] = np.nan
    r = run(BUY + "assume { delisting loses 50% }", p)
    assert r.trades[0].exit_date == p.dates[4 + QUIET_DAYS]
    assert r.equity[-1] == pytest.approx(500)


def codes(extra):
    src = f"universe u {{ NIFTY50_PIT }}\nstrategy t on u {{\n{ALWAYS}{TRIP[TRIP.index('exit') :]}assume {{ {extra} }}\n}}"
    return {d.code for d in check(parse_one(src)).errors}


@pytest.mark.parametrize(
    "good",
    [
        "fill at most 5% of volume",
        "cost impact 10 bps at 1% of volume cost 0.1%",
        "cash earns 6% short costs 8%",
        "delisting loses 100%",
    ],
)
def test_lines_check_clean_and_only_once(good):
    assert not codes(good)
    assert Code.E104 in codes(good + " " + good)


@pytest.mark.parametrize(
    "bad",
    [
        "fill at most 0% of volume",
        "fill at most 101% of volume",
        "cost impact 100% at 1% of volume",
        "cost impact 1% at 0% of volume",
        "cash earns 100%",
        "short costs 100%",
        "delisting loses 101%",
    ],
)
def test_bad_numbers(bad):
    assert codes(bad) == {Code.E106}


def test_the_words_are_still_free_as_names():
    src = """universe u { NIFTY50_PIT }
    strategy t on u {
        signal cash = close
        signal impact = cash[1] + volume
        entry long when impact > cash execute_at price(next_open)
        assume { fill at most 5% of volume }
    }"""
    assert check(parse_one(src)).ok
