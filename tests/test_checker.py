"""Unit tests for individual typing rules and for the error messages."""

import pytest

from nick.avail import Avail, Phase
from nick.catalog import Environment, UniverseInfo
from nick.checker import check
from nick.diagnostics import Code
from nick.parser import parse_one


def wrap(body: str, base: str = "NIFTY50_PIT") -> str:
    return f"universe u {{ {base} }}\nstrategy t on u {{\n{body}\n}}\n"


def parse(body: str, base: str = "NIFTY50_PIT"):
    return parse_one(wrap(body, base))


def run(body: str, env: Environment | None = None):
    return check(parse(body), env)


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
        ('resample(close, "W", "last", align = "start")', Avail.at(6, Phase.CLOSE)),
        ('resample(close, "M", "sum")', CLOSE),
        ("if(open > 1, close[1], open)", Avail.at(0, Phase.OPEN)),
        ("3 * 2", None),
    ],
)
def test_inferred_stamps(expr, stamp):
    r = run(f"signal x = {expr}\nentry long when x > 0 execute_at price(next_close)\n")
    got = r.signal_stamps["x"]
    if stamp is None:
        assert got.is_always
    else:
        assert got == stamp


@pytest.mark.parametrize(
    "expr", ["zscore(close)", "mean(close)", "bfill(close)", "interpolate(open)"]
)
def test_never_known(expr):
    r = run(f"signal x = {expr}\nentry long when x > 0 execute_at price(next_open)\n")
    assert r.signal_stamps["x"].is_never


def test_strict_rule_message():
    src = "signal s = close > sma(close, 20)\nentry long when s execute_at price(close)\n"
    r = check(parse(src))
    [d] = r.errors
    assert d.code is Code.E001
    out = d.render(src, "x.nick")
    assert "executes at close of t" in out
    assert "x.nick:4:17" in out
    assert "execute_at price(next_open)" in (d.help or "")


def test_future_error_points_at_the_future_read():
    src = "signal up = future(close, 1) > close\nentry long when up execute_at price(next_open)\n"
    [d] = check(parse(src)).errors
    assert d.code is Code.E002
    assert (d.span.line, d.span.col) == (3, 13)


def test_errors_only_at_decisions():
    r = run(
        "signal unused = zscore(close)\nentry long when close > open execute_at price(next_open)\n"
    )
    assert r.ok
    assert any(w.code is Code.W002 for w in r.diagnostics)


def test_cancelled_lead_is_timing_not_future():
    assert codes("entry long when future(close, 1)[1] > 0 execute_at price(close)\n") == {"E001"}
    assert codes("entry long when future(close, 1)[1] > 0 execute_at price(next_open)\n") == set()


def test_annotation_weakening_is_allowed_and_used_downstream():
    r = run("signal s @close = open\nentry long when s execute_at price(close)\n")
    assert r.signal_stamps["s"] == CLOSE
    assert {d.code for d in r.errors} == {Code.E102, Code.E001}


def test_annotation_too_early():
    assert codes(
        "signal s @open = close\nentry long when s[1] > 0 execute_at price(next_open)\n"
    ) == {"E005"}


def test_recursion_least_fixed_point():
    r = run(
        "signal s = if_missing(s[1], 0) * 0.5 + close[1]\nentry long when s > 0 execute_at price(open)\n"
    )
    assert r.ok and r.signal_stamps["s"] == Avail.at(-1, Phase.CLOSE)


def test_mutual_recursion():
    body = "signal a = if_missing(b[1], 0) + close\nsignal b = a * 2\nentry long when b > 0 execute_at price(next_open)\n"
    assert run(body).ok
    body0 = "signal a = b + close\nsignal b = a * 2\nentry long when b > 0 execute_at price(next_open)\n"
    assert codes(body0) == {"E009"}


def test_window_over_self_is_circular():
    assert codes("signal s = sma(s, 3)\nentry long when s > 0 execute_at price(next_open)\n") == {
        "E009"
    }


@pytest.mark.parametrize(
    "body,code",
    [
        ("entry long when sma(close, n) > 0 execute_at price(next_open)\n", "E100"),
        ("entry long when sma(close) > 0 execute_at price(next_open)\n", "E101"),
        ("entry long when sma(close, 2, foo = 1) > 0 execute_at price(next_open)\n", "E101"),
        ("entry long when close + 1 execute_at price(next_open)\n", "E102"),
        ("entry long when (close > 1) + 1 > 0 execute_at price(next_open)\n", "E102"),
        ("entry long when sma(close, volume) > 0 execute_at price(next_open)\n", "E103"),
        ("entry long when close[volume] > 0 execute_at price(next_open)\n", "E103"),
        ("entry long when sma(close, 0) > 0 execute_at price(next_open)\n", "E106"),
        ("entry long when sma(close, 2.5) > 0 execute_at price(next_open)\n", "E103"),
        ("signal close = open\nentry long when open > 0 execute_at price(next_open)\n", "E104"),
        (
            "signal a = open\nsignal a = open\nentry long when a > 0 execute_at price(next_open)\n",
            "E104",
        ),
        ("exit when close > 0 execute_at price(next_open)\n", "E105"),
        ("allow lookahead\nentry long when close > 0 execute_at price(next_open)\n", "E106"),
        ("entry long when close > 0 execute_at price(next_open)\nassume { cost 150% }\n", "E106"),
        ('entry long when resample(close, "D", "last") > 0 execute_at price(next_open)\n', "E106"),
    ],
)
def test_static_errors(body, code):
    assert code in codes(body)


def test_did_you_mean():
    [d] = run(
        "signal fast = sma(close, 5)\nentry long when fats > 0 execute_at price(next_open)\n"
    ).errors
    assert d.help == "did you mean `fast`?"


def test_constants_fold_into_windows_and_lags():
    assert run(
        "int n = 10\nint k = 2\nentry long when sma(close[k - 1], n * 2) > 0 execute_at price(next_open)\n"
    ).ok
    assert codes("int k = -1\nentry long when close[k] > 0 execute_at price(next_open)\n") == {
        "E002"
    }


def test_survivorship_allowed_is_reported():
    r = check(
        parse(
            "allow survivorship\nentry long when close > 0 execute_at price(next_open)\n", "NIFTY50"
        )
    )
    assert r.ok
    assert r.assumptions and "survivorship" in r.assumptions[0]
    assert any(d.code is Code.W001 for d in r.diagnostics)


def test_allow_does_not_cover_real_leaks():
    r = check(
        parse("allow survivorship\nentry long when zscore(close) > 0 execute_at price(next_open)\n")
    )
    assert {d.code for d in r.errors} == {Code.E003}


def test_environment_can_mark_universe_point_in_time():
    env = Environment()
    env.universes["NIFTY50"] = UniverseInfo("NIFTY50", True, "loaded with history")
    r = check(parse("entry long when close > 0 execute_at price(next_open)\n", "NIFTY50"), env)
    assert r.ok


def test_allocation_must_be_known_before_entry():
    body = "entry long when close[1] > 0 execute_at price(close)\nallocate 5 stocks by inverse_volatility(rolling_std(close, 5))\n"
    assert codes(body) == {"E001"}
    body = "entry long when close > 0 execute_at price(next_open)\nallocate 5 stocks by inverse_volatility(rolling_std(close, 5))\n"
    assert codes(body) == set()


def test_data_publication_lag_stamps():
    r = run(
        "data e = fundamentals.eps known_at(report_date + 1)\nsignal x = e\n"
        "entry long when x > 0 execute_at price(close)\n"
    )
    assert r.ok and r.signal_stamps["x"] == Avail.at(-1, Phase.POST_CLOSE)
    r = run(
        "data e = fundamentals.eps known_at(report_date)\nentry long when e > 0 execute_at price(close)\n"
    )
    assert {d.code for d in r.errors} == {Code.E001}


def test_cross_section_needs_point_in_time_membership():
    src = "entry long when rank(close[1]) > 0.5 execute_at price(open)\n"
    assert {d.code for d in check(parse(src, "NIFTY50")).errors} == {Code.E008}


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
    rule = "entry long when {} execute_at price(next_open)\n"
    assert "E100" in codes(rule.format(old))
    cond = new if new.startswith(("climbing", "dropping")) else new + " > 0"
    assert codes(rule.format(cond)) == set()


END = "    allocate 5 stocks equally best by volume[1] assume { cost 0% cash earns 0% }\n"


def program(src: str):
    from nick.checker import check_program
    from nick.parser import parse as parse_program

    return check_program(parse_program(src))


def test_strategy_needs_a_declared_universe():
    r = program(
        "strategy t on nifty {\n    entry long when close[1] > 0 execute_at price(open)\n"
        + END
        + "}\n"
    )
    [d] = r.errors
    assert d.code is Code.E100 and "unknown universe `nifty`" in d.message
    assert (d.span.line, d.span.col) == (1, 15) and "universe nifty {" in (d.help or "")


def test_universe_base_must_exist():
    r = program(
        "universe u { SP500 }\nstrategy t on u {\n    entry long when close[1] > 0 execute_at price(open)\n"
        + END
        + "}\n"
    )
    [d] = r.errors
    assert d.code is Code.E100 and (d.span.line, d.span.col) == (1, 14)


def test_shared_universe_and_duplicates():
    src = (
        "universe u { NIFTY50_PIT }\nuniverse u { NIFTY50 }\nuniverse spare { NIFTY50_PIT }\n"
        "strategy a on u {\n    entry long when close[1] > 0 execute_at price(open)\n}\n"
        "strategy a on u {\n    entry long when close[1] > 0 execute_at price(open)\n}\n"
    )
    r = program(src)
    msgs = [d.message for d in r.all_diagnostics]
    assert "universe `u` is declared twice" in msgs
    assert "strategy `a` is declared twice" in msgs
    assert "universe `spare` is not used by any strategy" in msgs


def test_file_needs_a_strategy():
    r = program("universe u { NIFTY50_PIT }\n")
    assert {d.code for d in r.errors} == {Code.E105}


def test_on_is_reserved():
    from nick.parser import ParseError

    with pytest.raises(ParseError):
        parse("signal on = close")


def test_old_header_no_longer_parses():
    from nick.parser import ParseError
    from nick.parser import parse as parse_program

    with pytest.raises(ParseError):
        parse_program(
            "strategy t\nuniverse NIFTY50_PIT\nentry long when close[1] > 0 execute_at price(open)\n"
        )


def test_constant_types():
    assert run(
        "float a = 0.5\nint n = 3\nbool f = true\nentry long when close[n] > a execute_at price(open)\n"
    ).ok
    [d] = run("int n = 2.5\nentry long when close[1] > n execute_at price(open)\n").errors
    assert d.code is Code.E102 and "declared int but its value is 2.5" in d.message
    assert "float" in (d.help or "")
    assert codes("float x = true\nentry long when close[1] > 0 execute_at price(open)\n") == {
        "E102"
    }
    assert codes("bool b = 1\nentry long when close[1] > 0 execute_at price(open)\n") == {"E102"}
    assert run("float x = 20\nentry long when close[1] > x execute_at price(open)\n").ok


def test_params_keyword_is_gone():
    from nick.parser import ParseError

    with pytest.raises(ParseError):
        parse("params n = 10\nentry long when close[1] > 0 execute_at price(open)\n")


def test_inverse_vol_is_renamed():
    body = "entry long when close[1] > 0 execute_at price(next_open)\nallocate 5 stocks by inverse_vol(rolling_std(close[1], 5))\n"
    assert not run(body).ok
    assert run(body.replace("inverse_vol", "inverse_volatility")).ok


def test_allocate():
    rule = "entry long when close[1] > 0 execute_at price(next_open)\n"
    assert run(rule + "int n = 3\nallocate n stocks equally\n").ok
    assert codes(rule + "allocate 2.5 stocks equally\n") == {"E103"}
    assert run(rule + "allocate 5 stocks by sma(close, 5)\n").ok
    assert run(rule + "allocate 5 stocks by momentum(close, 20) ** 2\n").ok
    assert codes(rule + "allocate 5 stocks by close > 1\n") == {"E102"}
    assert codes(
        rule + "allocate 5 stocks by inverse_volatility(close[1], max_positions = 3)\n"
    ) == {"E101"}
    assert codes(rule + "allocate 5 stocks equally\nallocate 5 stocks equally\n") == {"E104"}
    from nick.parser import ParseError

    with pytest.raises(ParseError):
        parse(rule + "size equal_weight(max_positions = 10)\n")


LATEST = "data eps = fundamentals_latest.eps known_at(report_date + 1)\nsignal s = eps\n"
ADJ = "signal s = adj_close\n"
RULE = "entry long when s > 0 execute_at price(next_open)\nexit when s < 0 execute_at price(next_open)\n"


@pytest.mark.parametrize(
    "body,allow,ok",
    [
        (LATEST, "restatements", True),
        (LATEST, "adjusted_prices", False),
        (ADJ, "adjusted_prices", True),
        (ADJ, "restatements", False),
    ],
)
def test_each_allow_accepts_only_its_own_problem(body, allow, ok):
    r = run(f"allow {allow}\n{body}{RULE}allocate 5 stocks equally")
    assert (Code.E006 not in {d.code for d in r.errors}) is ok


def test_e006_help_names_the_right_allow():
    r = run(f"{ADJ}{RULE}allocate 5 stocks equally")
    assert any("allow adjusted_prices" in (d.help or "") for d in r.errors)
    r = run(f"{LATEST}{RULE}allocate 5 stocks equally")
    assert any("allow restatements" in (d.help or "") for d in r.errors)


def test_exit_sides_parse():
    from nick import ast as A

    s = parse(
        "signal s = close\nentry long when s > 1 execute_at price(next_open)\n"
        "exit long when s < 1 execute_at price(next_open)\nexit when s < 0 execute_at price(next_open)\n"
        "allocate 5 stocks equally"
    )
    assert [r.action for r in s.of_type(A.Rule)] == ["enter_long", "exit_long", "exit"]


def test_exit_short_without_entry_short_warns():
    r = run(
        "signal s = close\nentry long when s > 1 execute_at price(next_open)\n"
        "exit short when s < 1 execute_at price(next_open)\nallocate 5 stocks equally"
    )
    assert not r.errors
    assert any("exit short` never fires" in d.message for d in r.diagnostics)


BASE = "signal s = close\nentry long when s > 1 execute_at price(next_open)\nallocate 5 stocks equally\n"


def test_cost_parts_may_differ_by_side():
    assert not run(BASE + "assume { cost stt 0.1% on sell cost stt 0.05% on buy }").errors


@pytest.mark.parametrize(
    "costs",
    [
        "assume { cost 0.1% cost 0.2% }",
        "assume { cost stt 0.1% cost stt 0.1% on sell }",
        "assume { cost x 1% cost x 2% }",
    ],
)
def test_same_cost_part_twice_is_an_error(costs):
    assert "E104" in {d.code.name for d in run(BASE + costs).errors}


def test_every_strategy_says_what_a_result_depends_on():
    start = "universe u { NIFTY50_PIT }\nstrategy t on u {\nentry long when close > 1 execute_at price(next_open)\n"
    allocate = "allocate 5 stocks equally best by volume\n"

    def wrong(rest):
        return [(d.code, d.message + (d.help or "")) for d in program(start + rest + "}\n").errors]

    assert not wrong(allocate + "assume { cost 0% cash earns 0% }")
    assert not wrong(allocate + "assume { cost stt 0.1% on sell cash earns 6% }")
    [(code, text)] = wrong(allocate + "assume { cost 0.1% }")
    assert code is Code.E105 and "add `cash earns 6%` to `assume`" in text
    [(_, text)] = wrong(allocate + "assume { cost impact 10 bps at 1% of volume cash earns 6% }")
    assert "add `cost 0.1%`" in text
    [(_, text)] = wrong(allocate)
    assert "assume {\n    cost 0.1%\n    cash earns 6%\n}" in text
    [(_, text)] = wrong("allocate 5 stocks equally assume { cost 0% cash earns 0% }")
    assert "`allocate` needs `best by`" in text
    [(_, text)] = wrong("assume { cost 0% cash earns 0% }")
    assert "how to split the money" in text
