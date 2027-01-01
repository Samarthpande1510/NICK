import pytest

from nick.builtins import BUILTINS
from nick.catalog import MARKET_FIELDS
from nick.checker import OTHER_FIELDS, OTHER_NAMES, check_program
from nick.parser import parse_all

PRE = "universe u { NIFTY50_PIT }\nstrategy t on u {\n"
POST = """
allocate 5 stocks equally best by volume[2]
assume { cost 0.1% interest 6% }
}
"""
RULE = "entry long when x > 1 execute_at price(next_open)\n"


def problems(source):
    program, broken = parse_all(source)
    return broken or check_program(program).all_diagnostics


# what was typed, and the same line after the fix
FIXED = [
    ("singal x = close", "signal x = close"),
    ("x = sma(close, 20)", "signal x = sma(close, 20)"),
    ("signal x sma(close, 20)", "signal x = sma(close, 20)"),
    ("signal x = sma(close 20)", "signal x = sma(close, 20)"),
    ("signal x = sma(close, 20", "signal x = sma(close, 20)"),
    ("signal x = sma(close, 20))", "signal x = sma(close, 20)"),
    ("signal x = close;", "signal x = close"),
    ("signal x = .5 * close", "signal x = 0.5 * close"),
    ("signal x = resample(close, 'W', \"last\")", 'signal x = resample(close, "W", "last")'),
    ("signal x = clsoe", "signal x = close"),
    ("signal x = SMA(close, 20)", "signal x = sma(close, 20)"),
    ("signal x = rsi(close, 14)", "signal x = relative_strength_index(close, 14)"),
    ("signal x = shift(close, 1)", "signal x = close[1]"),
    ("signal x = zscore(close)", "signal x = expanding_zscore(close)"),
    ("signal x = adj_close", "signal x = close"),
    ("signal x = adj_close / sma(adj_close, 9)", "signal x = close / sma(close, 9)"),
    ("signal x @open = close", "signal x @close = close"),
    ("signal x @clsoe = close", "signal x @close = close"),
    ("data x = esg.score", "data x = esg.score known_at(publish_date + 1)"),
]
FIXED_RULES = [
    ("entry when close > 1", "entry long when close > 1"),
    ("buy when close > 1", "entry long when close > 1"),
    ("entry long close > 1", "entry long when close > 1"),
    ("entry long when close = 1", "entry long when close == 1"),
    ("entry long when close > 1&&open > 1", "entry long when close > 1 and open > 1"),
    ("entry long when close > 1 AND open > 1", "entry long when close > 1 and open > 1"),
    ("entry long when !(close > 1)", "entry long when not (close > 1)"),
]


@pytest.mark.parametrize("typed, fixed", FIXED)
def test_the_offered_fix_works(typed, fixed):
    source = PRE + RULE + typed + POST
    (d,) = problems(source)
    after = d.fix.apply(source)
    assert after == PRE + RULE + fixed + POST
    assert not problems(after)
    assert f"= try:  {fixed}" in d.render(source)


@pytest.mark.parametrize("typed, fixed", FIXED_RULES)
def test_the_offered_fix_works_in_rules(typed, fixed):
    at = " execute_at price(next_open)"
    source = PRE + typed + at + POST
    (d,) = problems(source)
    assert d.fix.apply(source) == PRE + fixed + at + POST
    assert not problems(PRE + fixed + at + POST)


@pytest.mark.parametrize(
    "typed, fixed",
    [
        ("execute_at price(close)", "execute_at price(next_open)"),
        ("execute_at price(nextopen)", "execute_at price(next_open)"),
        ("execute_at next_open", "execute_at price(next_open)"),
        ("execute at price(next_open)", "execute_at price(next_open)"),
        ("", "execute_at price(next_open)"),
    ],
)
def test_trade_times(typed, fixed):
    source = PRE + f"entry long when close > 1 {typed}".rstrip() + POST
    (d,) = problems(source)
    assert d.fix.apply(source) == PRE + f"entry long when close > 1 {fixed}" + POST


@pytest.mark.parametrize(
    "typed, says",
    [
        ("signal x = 5% * close", "0.05"),
        ("signal x = close > 1 ? 2 : 3", "if(condition, a, b)"),
        ("signal data = close", "my_data"),
        ("signal x = close[t-1]", "yesterday"),
        ("signal x = close(1)", "close[1]"),
        ("signal x = sma", "needs brackets"),
        ("signal x = nothing_like_it", "signal nothing_like_it ="),
        ("signal x = sma(close)", "moving average"),
        ("signal x = 1 < close < 5", "between"),
    ],
)
def test_help_without_a_fix(typed, says):
    (d,) = problems(PRE + RULE + typed + POST)
    assert says in d.help and d.fix is None


def test_every_mistake_is_shown_at_once():
    source = PRE + "singal a = 1\nsignal b = sma(close 5)\nentry when b > 1\n" + POST.strip()
    source += "\nstrategy t2 on u {\n  exit whne close > 1 execute_at price(open)\n}\n"
    assert [d.span.line for d in problems(source)] == [3, 4, 5, 10]


def test_a_missing_brace_points_at_the_open_one():
    source = "strategy a on u {\n entry long when close > 1 execute_at price(next_open)\n"
    (d,) = problems(source)
    assert "line 1 is never closed" in d.message and d.span.line == 1
    assert parse_all(d.fix.apply(source))[1] == []
    (d,) = problems(source + "strategy b on u {\n}\n")
    assert parse_all(d.fix.apply(source + "strategy b on u {\n}\n"))[1] == []


def test_missing_assume_and_universe_are_added():
    source = "strategy t on mine {\n    entry long when close > 1 execute_at price(next_open)\n"
    source += "    allocate 5 stocks equally best by volume\n}\n"
    for _ in range(2):
        source = problems(source)[0].fix.apply(source)
    assert not problems(source)
    source = source.replace("        cost 0.1%\n", "")
    (d,) = problems(source)
    assert not problems(d.fix.apply(source))


def test_other_names_lead_somewhere():
    assert set(OTHER_NAMES.values()) <= set(BUILTINS)
    assert not set(OTHER_NAMES) & set(BUILTINS)
    assert set(OTHER_FIELDS.values()) <= {*MARKET_FIELDS, "true", "false"}


def test_random_damage_never_crashes():
    import random
    from pathlib import Path

    rng = random.Random(1)
    files = sorted((Path(__file__).parent.parent / "corpus/clean").glob("*.nick"))
    for f in files:
        source = f.read_text(encoding="utf-8")
        for _ in range(12):
            a = rng.randrange(len(source))
            cut = rng.randrange(0, 9)
            junk = rng.choice(["", "", "}", "{", "(", ")", "=", "&&", "'", "?", "é", "signal", ","])
            broken = source[:a] + junk + source[a + cut :]
            for d in problems(broken):
                d.render(broken)
                if d.fix:
                    d.fix.apply(broken)


def test_cash_earns_is_now_interest():
    source = PRE + RULE + "signal x = close" + POST
    (d,) = problems(source.replace("interest 6%", "cash earns 6%"))
    assert "`cash earns` is now written `interest`" in d.message
    assert d.fix.apply(source.replace("interest 6%", "cash earns 6%")) == source


def test_a_signal_may_be_called_interest():
    source = PRE + RULE + "signal interest = close[1]\nsignal x = interest * 2" + POST
    assert problems(source) == []


@pytest.mark.parametrize(
    "old, new",
    [
        ("on conflict exit", "on_conflict_exit"),
        ("on_conflict entry", "on_conflict_entry"),
        ("on_conflict_exit", "on_conflict_exit"),
        ("add up to 3 times", "add_upto 3 times"),
        ("add_upto 3 times", "add_upto 3 times"),
    ],
)
def test_entry_options_move_to_the_entry_lines(old, new):
    entries = (
        "entry long when close > 1 execute_at price(next_open{0})\n"
        "entry short when close < 1 execute_at price(next_open, limit = max(close, 1)){0}\n"
        "signal x = close\n"
    ).replace("next_open{0})", "next_open){0}")
    source = PRE + entries.replace("{0}", "") + old + "\n" + POST
    (d,) = problems(source)
    assert "end of an `entry` line" in d.message
    assert d.fix.apply(source) == PRE + entries.replace("{0}", " " + new) + POST


def test_old_spelling_on_the_entry_line():
    entry = "entry long when close > 1 execute_at price(next_open) "
    source = PRE + entry + "add up to 3 times on conflict exit\n" + POST
    d = problems(source)[0]
    assert "now written `add_upto`" in d.message
    source = d.fix.apply(source)
    (d,) = problems(source)
    assert "now written `on_conflict_exit`" in d.message
    assert d.fix.apply(source) == PRE + entry + "add_upto 3 times on_conflict_exit\n" + POST
