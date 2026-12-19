"""NICK's built-in functions and their availability rules.

Fonseca's checker treats value operations as opaque, which is sound but causes
false rejections. NICK instead has a closed set of built-ins whose timing is
known exactly, and gives each one a precise availability rule. Every rule below
is one of a few shapes:

``POINTWISE``     stamp = join of the argument stamps (Fonseca's T-OP).
``WINDOW``        a causal window over the last ``n`` bars, ending at ``t``. The
                  newest input is the latest, so stamp = join of the arguments
                  (T-Window). With ``center=true`` the window reaches ``(n-1)//2``
                  bars ahead, so the stamp moves that far into the future.
``EXPANDING``     all bars from the start up to ``t`` (T-Scan): join of arguments.
``LEAD``          ``x`` read ``k`` bars ahead: stamp shifted by ``+k``.
``FULL_SAMPLE``   uses every bar, including the last one in the data: ``NEVER``.
``BACKFILL``      fills a gap from the *next* valid value: ``NEVER`` (unbounded lead).
``CROSS_SECTION`` across the universe on the same bar: join of the arguments and
                  of the universe membership stamp.
``RESAMPLE``      aggregate into weeks or months. ``align="end"`` gives each bar the
                  last *completed* period (causal). ``align="start"`` stamps the
                  whole period with its final value, which reaches up to one
                  period minus one bar ahead.

A built-in may also declare its *homogeneity degree*: f(c*x) = c**d * f(x). The
engine uses it to adjust windows point-in-time for splits (see ``nick.data``).
"""

from __future__ import annotations

import enum
from dataclasses import dataclass


class Ty(enum.Enum):
    NUM = "number"
    BOOL = "bool"
    STR = "string"


class Arg(enum.Enum):
    SERIES = "series"  # any numeric expression (series or constant)
    BOOL_SERIES = "bool series"
    WINDOW = "window length"  # compile-time integer >= 1
    BARS = "bar count"  # compile-time integer >= 0
    CONST = "constant number"  # compile-time number
    PERIOD = "period"  # "W" or "M"
    HOW = "aggregation"  # "last", "first", "mean", "sum", "max", "min"


class Timing(enum.Enum):
    POINTWISE = "pointwise"
    WINDOW = "causal window"
    EXPANDING = "expanding window"
    LEAD = "reads ahead"
    FULL_SAMPLE = "full sample"
    BACKFILL = "back-fill"
    CROSS_SECTION = "cross-section"
    RESAMPLE = "resample"


@dataclass(frozen=True, slots=True)
class Builtin:
    name: str
    args: tuple[Arg, ...]
    result: Ty
    timing: Timing
    doc: str
    optional: tuple[tuple[str, Arg], ...] = ()  # keyword arguments with defaults
    homogeneity: int | None = None
    fix: str | None = None  # suggested replacement when the rule rejects it
    # Extra bars of history the function reads beyond its window (e.g. crosses_* read t-1).
    extra_lookback: int = 0


S, B, W, C = Arg.SERIES, Arg.BOOL_SERIES, Arg.WINDOW, Arg.CONST
CENTER = (("center", Arg.CONST),)

_ALL: list[Builtin] = [
    # -- pointwise ------------------------------------------------------------
    Builtin("abs", (S,), Ty.NUM, Timing.POINTWISE, "Absolute value.", homogeneity=1),
    Builtin("log", (S,), Ty.NUM, Timing.POINTWISE, "Natural logarithm."),
    Builtin("exp", (S,), Ty.NUM, Timing.POINTWISE, "Exponential."),
    Builtin("sqrt", (S,), Ty.NUM, Timing.POINTWISE, "Square root."),
    Builtin("sign", (S,), Ty.NUM, Timing.POINTWISE, "-1, 0 or 1.", homogeneity=0),
    Builtin("min", (S, S), Ty.NUM, Timing.POINTWISE, "Smaller of two values.", homogeneity=1),
    Builtin("max", (S, S), Ty.NUM, Timing.POINTWISE, "Larger of two values.", homogeneity=1),
    Builtin("clip", (S, C, C), Ty.NUM, Timing.POINTWISE, "Limit to [lo, hi]."),
    Builtin("nz", (S, S), Ty.NUM, Timing.POINTWISE, "Replace a missing value with another value."),
    Builtin(
        "ffill",
        (S,),
        Ty.NUM,
        Timing.EXPANDING,
        "Carry the last known value forward over gaps.",
        homogeneity=1,
    ),
    # -- causal windows ---------------------------------------------------------
    Builtin("sma", (S, W), Ty.NUM, Timing.WINDOW, "Simple moving average.", CENTER, 1),
    Builtin("ema", (S, W), Ty.NUM, Timing.WINDOW, "Exponential moving average, span n.", (), 1),
    Builtin("wma", (S, W), Ty.NUM, Timing.WINDOW, "Linearly weighted moving average.", CENTER, 1),
    Builtin("rolling_sum", (S, W), Ty.NUM, Timing.WINDOW, "Sum of the last n bars.", CENTER, 1),
    Builtin(
        "rolling_std",
        (S, W),
        Ty.NUM,
        Timing.WINDOW,
        "Sample std. dev. of the last n bars.",
        CENTER,
        1,
    ),
    Builtin("rolling_min", (S, W), Ty.NUM, Timing.WINDOW, "Lowest of the last n bars.", CENTER, 1),
    Builtin("rolling_max", (S, W), Ty.NUM, Timing.WINDOW, "Highest of the last n bars.", CENTER, 1),
    Builtin(
        "rolling_zscore",
        (S, W),
        Ty.NUM,
        Timing.WINDOW,
        "(x - mean) / std over the last n bars.",
        CENTER,
        0,
    ),
    Builtin(
        "rolling_rank",
        (S, W),
        Ty.NUM,
        Timing.WINDOW,
        "Percentile of x within its last n bars, in [0, 1].",
        (),
        0,
    ),
    Builtin(
        "rsi",
        (S, W),
        Ty.NUM,
        Timing.WINDOW,
        "Relative strength index (Wilder).",
        (),
        0,
        extra_lookback=1,
    ),
    Builtin("returns", (S, W), Ty.NUM, Timing.WINDOW, "x / x[n] - 1.", (), 0),
    Builtin("log_returns", (S, W), Ty.NUM, Timing.WINDOW, "log(x / x[n]).", (), 0),
    Builtin("momentum", (S, W), Ty.NUM, Timing.WINDOW, "x - x[n].", (), 1),
    Builtin(
        "crosses_above",
        (S, S),
        Ty.BOOL,
        Timing.WINDOW,
        "a > b now and a <= b one bar ago.",
        (),
        0,
        extra_lookback=1,
    ),
    Builtin(
        "crosses_below",
        (S, S),
        Ty.BOOL,
        Timing.WINDOW,
        "a < b now and a >= b one bar ago.",
        (),
        0,
        extra_lookback=1,
    ),
    Builtin(
        "rising", (S, W), Ty.BOOL, Timing.WINDOW, "x increased on each of the last n bars.", (), 0
    ),
    Builtin(
        "falling", (S, W), Ty.BOOL, Timing.WINDOW, "x decreased on each of the last n bars.", (), 0
    ),
    # -- expanding ---------------------------------------------------------------
    Builtin("cumsum", (S,), Ty.NUM, Timing.EXPANDING, "Running sum from the first bar.", (), 1),
    Builtin("cummax", (S,), Ty.NUM, Timing.EXPANDING, "Running maximum.", (), 1),
    Builtin("cummin", (S,), Ty.NUM, Timing.EXPANDING, "Running minimum.", (), 1),
    Builtin("expanding_mean", (S,), Ty.NUM, Timing.EXPANDING, "Mean of all bars up to t.", (), 1),
    Builtin(
        "expanding_std", (S,), Ty.NUM, Timing.EXPANDING, "Std. dev. of all bars up to t.", (), 1
    ),
    Builtin(
        "expanding_zscore",
        (S,),
        Ty.NUM,
        Timing.EXPANDING,
        "(x - mean) / std using all bars up to t.",
        (),
        0,
    ),
    Builtin("bars_since", (B,), Ty.NUM, Timing.EXPANDING, "Bars since cond was last true."),
    # -- reads the future (always rejected unless lagged back) ---------------------
    Builtin(
        "future",
        (S, Arg.BARS),
        Ty.NUM,
        Timing.LEAD,
        "x, k bars ahead.",
        fix="use x[k] to look back, not ahead",
    ),
    Builtin(
        "lead",
        (S, Arg.BARS),
        Ty.NUM,
        Timing.LEAD,
        "x, k bars ahead (same as future).",
        fix="use x[k] to look back, not ahead",
    ),
    # -- full-sample statistics ----------------------------------------------------
    Builtin(
        "zscore",
        (S,),
        Ty.NUM,
        Timing.FULL_SAMPLE,
        "(x - mean) / std over the whole dataset.",
        fix="use rolling_zscore(x, n) or expanding_zscore(x)",
    ),
    Builtin(
        "mean",
        (S,),
        Ty.NUM,
        Timing.FULL_SAMPLE,
        "Mean over the whole dataset.",
        fix="use sma(x, n) or expanding_mean(x)",
    ),
    Builtin(
        "std",
        (S,),
        Ty.NUM,
        Timing.FULL_SAMPLE,
        "Std. dev. over the whole dataset.",
        fix="use rolling_std(x, n) or expanding_std(x)",
    ),
    Builtin(
        "demean",
        (S,),
        Ty.NUM,
        Timing.FULL_SAMPLE,
        "x minus its full-sample mean.",
        fix="use x - sma(x, n)",
    ),
    Builtin(
        "minmax",
        (S,),
        Ty.NUM,
        Timing.FULL_SAMPLE,
        "Scale x to [0, 1] with the full-sample min and max.",
        fix="use rolling_rank(x, n), or scale with rolling_min and rolling_max",
    ),
    Builtin(
        "quantile",
        (S, C),
        Ty.NUM,
        Timing.FULL_SAMPLE,
        "The q-quantile of x over the whole dataset.",
        fix="use rolling_rank(x, n) and compare it with q",
    ),
    # -- gap filling from the future ---------------------------------------------------
    Builtin(
        "bfill",
        (S,),
        Ty.NUM,
        Timing.BACKFILL,
        "Fill gaps with the next valid value.",
        fix="use ffill(x), which carries the last known value forward",
    ),
    Builtin(
        "interpolate",
        (S,),
        Ty.NUM,
        Timing.BACKFILL,
        "Linear interpolation between the previous and next valid values.",
        fix="use ffill(x)",
    ),
    # -- cross-sectional (same bar, across the universe) -----------------------------
    Builtin(
        "rank",
        (S,),
        Ty.NUM,
        Timing.CROSS_SECTION,
        "Percentile rank across the universe, in [0, 1].",
        (),
        0,
    ),
    Builtin("cs_zscore", (S,), Ty.NUM, Timing.CROSS_SECTION, "z-score across the universe.", (), 0),
    Builtin("cs_demean", (S,), Ty.NUM, Timing.CROSS_SECTION, "x minus the universe mean.", (), 1),
    Builtin(
        "top",
        (S, Arg.BARS),
        Ty.BOOL,
        Timing.CROSS_SECTION,
        "True for the k members with the largest x.",
        (),
        0,
    ),
    Builtin(
        "bottom",
        (S, Arg.BARS),
        Ty.BOOL,
        Timing.CROSS_SECTION,
        "True for the k members with the smallest x.",
        (),
        0,
    ),
    # -- resampling ----------------------------------------------------------------------
    Builtin(
        "resample",
        (S, Arg.PERIOD, Arg.HOW),
        Ty.NUM,
        Timing.RESAMPLE,
        'Aggregate x by week ("W") or month ("M"). align="end" (default) gives each bar the '
        'last completed period; align="start" labels a period with its own final value.',
        (("align", Arg.PERIOD),),
        fix='use align="end" (the default), which only uses completed periods',
    ),
]

BUILTINS: dict[str, Builtin] = {b.name: b for b in _ALL}

# Longest possible period in trading bars, for align="start" resampling.
# A calendar week has at most 5 trading days and a month at most 23.
PERIOD_MAX_BARS = {"W": 5, "M": 23}
HOWS = {"last", "first", "mean", "sum", "max", "min"}

# Builtins whose windows step to the left by one extra bar (they read x[1]).
STRATEGY_FUNCTIONS = {"equal_weight", "inverse_vol"}
