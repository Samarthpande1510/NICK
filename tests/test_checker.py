"""Unit tests for individual typing rules and for the error messages."""

import pytest

from nick.avail import Avail, Phase
from nick.catalog import Environment, UniverseInfo
from nick.checker import check
from nick.diagnostics import Code
from nick.parser import parse

HEAD = "strategy t\nuniverse NIFTY50_PIT\n"


def run(body: str, env: Environment | None = None):
    return check(parse(HEAD + body), env)


def codes(body: str) -> set[str]:
    return {d.code.name for d in run(body).errors}


CLOSE = Avail.at(0, Phase.CLOSE)


@pytest.mark.parametrize(
    "expr,stamp",
    [
        ("open", Avail.at(0, Phase.OPEN)),
        ("close", CLOSE),
        ("close[1]", Avail.at(-1, Phase.CLOSE)),
        ("close[2] + open[1]", Avail.at(-1, Phase.OPEN)),
        ("sma(close, 20)", CLOSE),
        ("sma(close[1], 20)", Avail.at(-1, Phase.CLOSE)),
        ("sma(close, 21, center = true)", Avail.at(10, Phase.CLOSE)),
        ("sma(close, 20, center = true)", Avail.at(9, Phase.CLOSE)),
        ("future(close, 3)", Avail.at(3, Phase.CLOSE)),
        ("future(close, 3)[3]", CLOSE),
        ("expanding_mean(open)", Avail.at(0, Phase.OPEN)),
        ('resample(close, "W", "last", align = "start")', Avail.at(4, Phase.CLOSE)),
        ('resample(close, "M", "sum")', CLOSE),
        ("if(open > 1, close[1], open)", Avail.at(0, Phase.OPEN)),
        ("3 * 2", None),
    ],
)
def test_inferred_stamps(expr, stamp):
    r = run(f"signal x = {expr}\nentry long when x > 0 execute at next_close\n")
    got = r.signal_stamps["x"]
    if stamp is None:
        assert got.is_always
    else:
        assert got == stamp


@pytest.mark.parametrize(
    "expr", ["zscore(close)", "mean(close)", "bfill(close)", "interpolate(open)"]
)
def test_never_known(expr):
    r = run(f"signal x = {expr}\nentry long when x > 0 execute at next_open\n")
    assert r.signal_stamps["x"].is_never


def test_strict_rule_message():
    src = HEAD + "signal s = close > sma(close, 20)\nentry long when s execute at close\n"
    r = check(parse(src))
    [d] = r.errors
    assert d.code is Code.E001
    out = d.render(src, "x.nick")
    assert "executes at close of t" in out
    assert "x.nick:4:17" in out
    assert "execute at next_open" in (d.help or "")


def test_future_error_points_at_the_future_read():
    src = HEAD + "signal up = future(close, 1) > close\nentry long when up execute at next_open\n"
    [d] = check(parse(src)).errors
    assert d.code is Code.E002
    assert (d.span.line, d.span.col) == (3, 13)


def test_errors_only_at_decisions():
    r = run("signal unused = zscore(close)\nentry long when close > open execute at next_open\n")
    assert r.ok
    assert any(w.code is Code.W002 for w in r.diagnostics)


def test_cancelled_lead_is_timing_not_future():
    assert codes("entry long when future(close, 1)[1] > 0 execute at close\n") == {"E001"}
    assert codes("entry long when future(close, 1)[1] > 0 execute at next_open\n") == set()


def test_annotation_weakening_is_allowed_and_used_downstream():
    r = run("signal s @close = open\nentry long when s execute at close\n")
    assert r.signal_stamps["s"] == CLOSE
    assert {d.code for d in r.errors} == {Code.E102, Code.E001}


def test_annotation_too_early():
    assert codes("signal s @open = close\nentry long when s[1] > 0 execute at next_open\n") == {
        "E005"
    }


def test_recursion_least_fixed_point():
    r = run(
        "signal s = if_missing(s[1], 0) * 0.5 + close[1]\nentry long when s > 0 execute at open\n"
    )
    assert r.ok and r.signal_stamps["s"] == Avail.at(-1, Phase.CLOSE)


def test_mutual_recursion():
    body = "signal a = if_missing(b[1], 0) + close\nsignal b = a * 2\nentry long when b > 0 execute at next_open\n"
    assert run(body).ok
    body0 = "signal a = b + close\nsignal b = a * 2\nentry long when b > 0 execute at next_open\n"
    assert codes(body0) == {"E009"}


def test_window_over_self_is_circular():
    assert codes("signal s = sma(s, 3)\nentry long when s > 0 execute at next_open\n") == {"E009"}


@pytest.mark.parametrize(
    "body,code",
    [
        ("entry long when sma(close, n) > 0 execute at next_open\n", "E100"),
        ("entry long when sma(close) > 0 execute at next_open\n", "E101"),
        ("entry long when sma(close, 2, foo = 1) > 0 execute at next_open\n", "E101"),
        ("entry long when close + 1 execute at next_open\n", "E102"),
        ("entry long when (close > 1) + 1 > 0 execute at next_open\n", "E102"),
        ("entry long when sma(close, volume) > 0 execute at next_open\n", "E103"),
        ("entry long when close[volume] > 0 execute at next_open\n", "E103"),
        ("entry long when sma(close, 0) > 0 execute at next_open\n", "E106"),
        ("entry long when sma(close, 2.5) > 0 execute at next_open\n", "E103"),
        ("signal close = open\nentry long when open > 0 execute at next_open\n", "E104"),
        ("signal a = open\nsignal a = open\nentry long when a > 0 execute at next_open\n", "E104"),
        ("exit when close > 0 execute at next_open\n", "E105"),
        ("allow lookahead\nentry long when close > 0 execute at next_open\n", "E106"),
        ("entry long when close > 0 execute at next_open\ncost 150%\n", "E106"),
        ('entry long when resample(close, "D", "last") > 0 execute at next_open\n', "E106"),
    ],
)
def test_static_errors(body, code):
    assert code in codes(body)


def test_did_you_mean():
    [d] = run("signal fast = sma(close, 5)\nentry long when fats > 0 execute at next_open\n").errors
    assert d.help == "did you mean `fast`?"


def test_params_fold_into_windows_and_lags():
    assert run(
        "params n = 10, k = 2\nentry long when sma(close[k - 1], n * 2) > 0 execute at next_open\n"
    ).ok
    assert codes("params k = -1\nentry long when close[k] > 0 execute at next_open\n") == {"E002"}


def test_survivorship_allowed_is_reported():
    r = check(
        parse(
            "strategy t\nuniverse NIFTY50\nallow survivorship\nentry long when close > 0 execute at next_open\n"
        )
    )
    assert r.ok
    assert r.assumptions and "survivorship" in r.assumptions[0]
    assert any(d.code is Code.W001 for d in r.diagnostics)


def test_allow_does_not_cover_real_leaks():
    r = check(
        parse(HEAD + "allow survivorship\nentry long when zscore(close) > 0 execute at next_open\n")
    )
    assert {d.code for d in r.errors} == {Code.E003}


def test_environment_can_mark_universe_point_in_time():
    env = Environment()
    env.universes["NIFTY50"] = UniverseInfo("NIFTY50", True, "loaded with history")
    r = check(
        parse("strategy t\nuniverse NIFTY50\nentry long when close > 0 execute at next_open\n"), env
    )
    assert r.ok


def test_size_must_be_known_before_entry():
    body = "entry long when close[1] > 0 execute at close\nsize inverse_vol(rolling_std(close, 5), max_positions = 5)\n"
    assert codes(body) == {"E001"}
    body = "entry long when close > 0 execute at next_open\nsize inverse_vol(rolling_std(close, 5), max_positions = 5)\n"
    assert codes(body) == set()


def test_data_publication_lag_stamps():
    r = run(
        "data e = fundamentals.eps known_at(report_date + 1)\nsignal x = e\n"
        "entry long when x > 0 execute at close\n"
    )
    assert r.ok and r.signal_stamps["x"] == Avail.at(-1, Phase.POST_CLOSE)
    r = run(
        "data e = fundamentals.eps known_at(report_date)\nentry long when e > 0 execute at close\n"
    )
    assert {d.code for d in r.errors} == {Code.E001}


def test_cross_section_needs_point_in_time_membership():
    src = "strategy t\nuniverse NIFTY50\nentry long when rank(close[1]) > 0.5 execute at open\n"
    assert {d.code for d in check(parse(src)).errors} == {Code.E008}


@pytest.mark.parametrize(
    "old,new",
    [
        ("abs(close)", "magnitude(close)"),
        ("nz(close, 0)", "if_missing(close, 0)"),
        ("rsi(close, 14)", "relative_strength_index(close, 14)"),
        ("rising(close, 3)", "climbing(close, 3)"),
        ("falling(close, 3)", "dropping(close, 3)"),
    ],
)
def test_renamed_builtins(old, new):
    rule = "entry long when {} execute at next_open\n"
    assert "E100" in codes(rule.format(old))
    cond = new if new.startswith(("climbing", "dropping")) else new + " > 0"
    assert codes(rule.format(cond)) == set()
