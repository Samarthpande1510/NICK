"""Availability type checker (after Fonseca 2026, with precise typing of built-ins)."""

from __future__ import annotations

import difflib
from dataclasses import dataclass, field

from nick import ast as A
from nick.avail import ALWAYS, ANNOTATION_NAMES, NEVER, Avail, ExecEvent, Phase, join_all
from nick.builtins import (
    BUILTINS,
    HOWS,
    PERIOD_MAX_BARS,
    Arg,
    Builtin,
    Timing,
    Ty,
)
from nick.catalog import MEMBERSHIP_STAMP, PUBLICATION_PHASE, Environment, Role
from nick.diagnostics import Code, Diagnostic, DiagnosticBag, Edit, Fix, Severity

ALLOWABLE = {
    "survivorship": Code.E008,
    "restatements": Code.E006,
    "adjusted_prices": Code.E006,
}

MEMBERS_HELP = "add `members(members.csv)` with the columns symbol, start and end"

_INF_SHIFT = 10**6

POSITION_VALUES = {
    "entry_price": "the price your entry filled at",
    "bars_held": "the number of bars since your entry filled",
    "pnl": "your profit so far, as a fraction of the entry price",
}

# what other languages and older NICK call these
OTHER_NAMES = {
    "abs": "magnitude",
    "nz": "if_missing",
    "fillna": "if_missing",
    "rsi": "relative_strength_index",
    "atr": "average_true_range",
    "rising": "climbing",
    "falling": "dropping",
    "inverse_vol": "inverse_volatility",
    "highest": "rolling_max",
    "lowest": "rolling_min",
    "rolling_mean": "sma",
    "moving_average": "sma",
    "average": "sma",
    "ma": "sma",
    "avg": "sma",
    "ewm": "ema",
    "stdev": "rolling_std",
    "stddev": "rolling_std",
    "rolling_stdev": "rolling_std",
    "sum": "rolling_sum",
    "crossover": "crosses_above",
    "cross_above": "crosses_above",
    "crossunder": "crosses_below",
    "cross_below": "crosses_below",
    "pct_change": "returns",
    "roc": "returns",
    "change": "momentum",
    "diff": "momentum",
    "median": "middle",
    "ln": "log",
    "beta": "rolling_slope",
    "regression": "rolling_slope",
    "linreg": "rolling_slope",
    "filtfilt": "two_sided_ema",
    "ffill_na": "ffill",
}
LAG_FUNCTIONS = {"shift", "lag", "delay", "ref", "previous", "prev"}
OTHER_FIELDS = {
    "price": "close",
    "vol": "volume",
    "adjusted_close": "close",
    "True": "true",
    "False": "false",
}

_PAST_VERSION = {
    "zscore": "expanding_zscore",
    "mean": "expanding_mean",
    "std": "expanding_std",
    "slope": "expanding_slope",
    "two_sided_ema": "ema",
    "bfill": "ffill",
    "interpolate": "ffill",
}

_CAUSE = {
    Code.E002: "a value from the future",
    Code.E003: "a statistic over the whole sample, including future bars",
    Code.E004: "a centered window that reads future bars",
    Code.E005: "a value declared earlier than it is known",
    Code.E006: "data that is not point-in-time",
    Code.E007: "data stamped with its period end instead of its publication date",
    Code.E008: "a universe that is not point-in-time",
    Code.E009: "a circular definition",
    Code.E010: "a gap filled from a later value",
    Code.E011: "a resample that labels a period before it ends",
}


@dataclass(frozen=True)
class Reason:
    text: str
    span: A.Span
    code: Code | None = None
    cause: Reason | None = None
    expr: A.Expr | None = None

    def root_code(self) -> Code | None:
        found: Reason | None = None
        r: Reason | None = self
        while r is not None:
            if r.code is not None:
                found = r
            r = r.cause
        return found.code if found else None

    def root(self) -> Reason:
        found: Reason = self
        r: Reason | None = self
        while r is not None:
            if r.code is not None:
                found = r
            r = r.cause
        if found.code is None:
            r = self
            while r.cause is not None:
                r = r.cause
            return r
        return found

    def chain(self) -> list[str]:
        out: list[str] = []
        r: Reason | None = self
        while r is not None:
            out.append(r.text)
            r = r.cause
        return out


@dataclass(frozen=True)
class Timed:
    ty: Ty
    stamp: Avail
    reason: Reason
    const: float | bool | str | None = None
    lead: int = 0

    @property
    def is_const(self) -> bool:
        return self.const is not None


def _join(items: list[Timed]) -> tuple[Avail, Reason | None]:
    best = _best(items)
    if best is None:
        return ALWAYS, None
    return best.stamp, best.reason


def _best(items: list[Timed]) -> Timed | None:
    best: Timed | None = None
    for t in items:
        if best is None or t.stamp > best.stamp:
            best = t
    return best


def _lead(items: list[Timed]) -> int:
    b = _best(items)
    return b.lead if b is not None else 0


@dataclass
class RuleInfo:
    rule: A.Rule
    stamp: Avail
    event: ExecEvent


@dataclass
class CheckResult:
    strategy: A.Strategy
    diagnostics: list[Diagnostic]
    params: dict[str, float | bool]
    signal_stamps: dict[str, Avail] = field(default_factory=dict)
    rules: list[RuleInfo] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not any(d.severity is Severity.ERROR for d in self.diagnostics)

    @property
    def errors(self) -> list[Diagnostic]:
        return [d for d in self.diagnostics if d.severity is Severity.ERROR]

    @property
    def lookahead_errors(self) -> list[Diagnostic]:
        return [d for d in self.errors if d.is_lookahead]

    def render(self, source: str | None = None, filename: str = "<input>") -> str:
        return "\n\n".join(d.render(source, filename) for d in self.diagnostics)


def call_shape(b: Builtin) -> str:
    return f"{b.name}({', '.join(a.value for a in b.args)})"


def _closest(name: str, pool: list[str]) -> str | None:
    if name.lower() in pool:
        return name.lower()
    m = difflib.get_close_matches(name, pool, n=1)
    return m[0] if m else None


def annotation(stamp: Avail) -> str | None:
    """The `@` label that means `stamp`, if there is one."""
    for back in range(1000) if stamp.bar < 0 else (0,):
        for name, base in ANNOTATION_NAMES.items():
            if base.shift(-back) == stamp:
                return f"@{name}[{back}]" if back and not base.is_always else f"@{name}"
    return None


def _word_span(e: A.Expr, word: str) -> A.Span:
    s = e.span
    return A.Span(s.line, s.col, s.line, s.col + len(word))


def _change(span: A.Span, new: str) -> Fix:
    return Fix.replace(f"change to `{new}`", span, new)


class _Checker:
    def __init__(self, strategy: A.Strategy, env: Environment) -> None:
        self.s = strategy
        self.env = env
        self.diags = DiagnosticBag()
        self.params: dict[str, float | bool] = {}
        self.signals: dict[str, A.Signal] = {}
        self.data: dict[str, tuple[A.Data, Avail, Reason]] = {}
        self.allowed: dict[Code, list[str]] = {}
        self.membership: tuple[Avail, Reason] = (ALWAYS, Reason("no universe", A.NOSPAN))
        self.stamps: dict[str, Timed] = {}
        self.assumptions: list[str] = []
        self._report = False
        self._rule: A.Rule | None = None
        self._used_position: set[str] = set()

    def err(
        self,
        code: Code,
        msg: str,
        span: A.Span,
        label: str = "",
        notes: tuple[str, ...] = (),
        help: str | None = None,
        fix: Fix | None = None,
    ) -> None:
        self.diags.add(Diagnostic(code, msg, span, label, notes, help, fix=fix))

    def expr_err(
        self,
        code: Code,
        msg: str,
        span: A.Span,
        label: str = "",
        help: str | None = None,
        fix: Fix | None = None,
    ) -> None:
        if self._report:
            self.err(code, msg, span, label, help=help, fix=fix)

    def _suggest(self, name: str, pool: list[str]) -> str | None:
        m = _closest(name, pool)
        return f"did you mean `{m}`?" if m else None

    def _names_in_scope(self) -> list[str]:
        return [*self.signals, *self.params, *self.data, *self.env.fields]

    def declare(self) -> None:
        seen: dict[str, A.Span] = {}

        def claim(name: str, span: A.Span) -> bool:
            if name in seen:
                self.err(Code.E104, f"`{name}` is defined twice", span, "redefined here")
                return False
            if name in self.env.fields or name in BUILTINS or name in POSITION_VALUES:
                self.err(
                    Code.E104,
                    f"`{name}` is a built-in name and cannot be redefined",
                    span,
                    help="choose another name",
                )
                return False
            seen[name] = span
            return True

        for d in self.s.decls:
            if isinstance(d, A.Allow):
                if d.what not in ALLOWABLE:
                    self.err(
                        Code.E106,
                        f"`allow {d.what}` is not an assumption NICK can accept",
                        d.span,
                        notes=(
                            "only data-quality assumptions can be allowed: "
                            + ", ".join(sorted(ALLOWABLE))
                            + "; a lead, a full-sample statistic or a timing leak can never be",
                        ),
                    )
                else:
                    self.allowed.setdefault(ALLOWABLE[d.what], []).append(d.what)

        for p in self.s.of_type(A.Param):
            if not claim(p.name, p.span):
                continue
            v = self.const_value(p.default)
            if v is None:
                self.err(Code.E103, f"value of `{p.name}` must be a constant", p.default.span)
                continue
            bad = (
                (p.type_name == "int" and (isinstance(v, bool) or not float(v).is_integer()))
                or (p.type_name == "float" and isinstance(v, bool))
                or (p.type_name == "bool" and not isinstance(v, bool))
            )
            if bad:
                shown = str(v).lower() if isinstance(v, bool) else f"{v:g}"
                self.err(
                    Code.E102,
                    f"`{p.name}` is declared {p.type_name} but its value is {shown}",
                    p.default.span,
                    help="use `float` for decimals"
                    if p.type_name == "int" and not isinstance(v, bool)
                    else None,
                )
            self.params[p.name] = v

        for dd in self.s.of_type(A.Data):
            if claim(dd.name, dd.span):
                self.declare_data(dd)

        universes = self.s.of_type(A.Universe)
        if not universes:
            if self.s.on:
                self.err(
                    Code.E100,
                    f"unknown universe `{self.s.on}`",
                    self.s.on_span,
                    help=f"declare it above the strategy: `universe {self.s.on} {{ NIFTY50_PIT }}`",
                    fix=Fix.replace(
                        f"add `universe {self.s.on}`",
                        self.s.block.start,
                        f"universe {self.s.on} {{ NIFTY50_PIT }}\n\n",
                    )
                    if self.s.block.line
                    else None,
                )
            else:
                self.err(Code.E105, "strategy has no universe", self.s.span)
        for u in universes[1:]:
            self.err(Code.E104, "only one universe may be declared", u.span)
        if universes:
            self.declare_universe(universes[0])

        for sig in self.s.of_type(A.Signal):
            if claim(sig.name, sig.span):
                self.signals[sig.name] = sig

        if not self.s.of_type(A.Rule):
            self.err(Code.E105, "strategy has no entry rule", self.s.span)
        rules = self.s.of_type(A.Rule)
        if rules and not any(r.action.startswith("enter") for r in rules):
            self.err(Code.E105, "strategy has exit rules but no entry rule", self.s.span)
        sides = {r.action.removeprefix("enter_") for r in rules if r.action.startswith("enter")}
        for r in rules:
            side = r.action.removeprefix("exit_")
            if r.action.startswith("exit_") and side not in sides:
                self.diags.add(
                    Diagnostic(
                        Code.W002,
                        f"`exit {side}` never fires: there is no `entry {side}` rule",
                        r.span,
                        help=f"use plain `exit` or add an `entry {side}` rule",
                        severity=Severity.WARNING,
                    )
                )
        leaving = [r for r in rules if r.on_leaving]
        for r in leaving[1:]:
            self.err(Code.E104, f"`{A.LEFT_UNIVERSE}` is declared twice", r.span)
        info = self.env.info(universes[0]) if universes else None
        if leaving and info is not None and not info.point_in_time:
            self.diags.add(
                Diagnostic(
                    Code.W002,
                    f"`{A.LEFT_UNIVERSE}` never fires: `{info.name}` uses "
                    + ("the same stocks" if universes[0].files else "today's members")
                    + " for every date",
                    leaving[0].span,
                    help=MEMBERS_HELP
                    if universes[0].files
                    else "use a point-in-time universe such as NIFTY50_PIT",
                    severity=Severity.WARNING,
                )
            )
        costs = self.s.of_type(A.Cost)
        for c in costs:
            if not (0 <= c.fraction < 1):
                self.err(Code.E106, "cost must be between 0% and 100%", c.span)
        seen_costs: set[tuple[str, str]] = set()
        for c in costs:
            cost_sides: tuple[str, ...] = ("buy", "sell") if c.side == "both" else (c.side,)
            if any((c.name, s) in seen_costs for s in cost_sides):
                what = "cost" if c.name == "total" else f"cost `{c.name}`"
                self.err(Code.E104, f"{what} is declared twice", c.span)
            seen_costs.update((c.name, s) for s in cost_sides)
        for z in self.s.of_type(A.Size)[1:]:
            self.err(Code.E104, "allocate is declared twice", z.span)
        twice: list[tuple[str, list[A.Span]]] = [
            ("on conflict", [d.span for d in self.s.of_type(A.OnConflict)]),
            ("add up to", [d.span for d in self.s.of_type(A.AddUpTo)]),
            ("best by", [d.span for d in self.s.of_type(A.Best)]),
            ("cost impact", [d.span for d in self.s.of_type(A.Impact)]),
            ("fill at most", [d.span for d in self.s.of_type(A.FillLimit)]),
            ("cash earns", [d.span for d in self.s.of_type(A.CashEarns)]),
            ("short costs", [d.span for d in self.s.of_type(A.ShortCosts)]),
            ("delisting loses", [d.span for d in self.s.of_type(A.Delisting)]),
        ]
        for what, spans in twice:
            for sp in spans[1:]:
                self.err(Code.E104, f"`{what}` is declared twice", sp)
        for f in self.s.of_type(A.FillLimit):
            if not 0 < f.fraction <= 1:
                self.err(Code.E106, "`fill at most` must be above 0% and up to 100%", f.span)
        for i in self.s.of_type(A.Impact):
            if i.fraction >= 1 or not 0 < i.at <= 1:
                self.err(
                    Code.E106,
                    "`cost impact` needs a cost below 100% and a volume above 0% and up to 100%",
                    i.span,
                )
        for name, rate, span in [
            *(("cash earns", d.rate, d.span) for d in self.s.of_type(A.CashEarns)),
            *(("short costs", d.rate, d.span) for d in self.s.of_type(A.ShortCosts)),
        ]:
            if rate >= 1:
                self.err(Code.E106, f"`{name}` is a yearly rate and must be below 100%", span)
        for x in self.s.of_type(A.Delisting):
            if x.loss > 1:
                self.err(Code.E106, "`delisting loses` can't be more than 100%", x.span)
        for a in self.s.of_type(A.AddUpTo):
            v = self.const_value(a.times)
            if not isinstance(v, float) or not v.is_integer() or v < 1:
                self.err(Code.E103, "`add up to` needs a whole number of at least 1", a.times.span)

    def declare_data(self, d: A.Data) -> None:
        self.data[d.name] = (d, ALWAYS, Reason(f"`{d.name}` (declaration has an error)", d.span))
        ds = self.env.datasets.get(d.source)
        if ds is None:
            self.err(
                Code.E100,
                f"unknown dataset `{d.source}`",
                d.span,
                help=self._suggest(d.source, list(self.env.datasets)),
            )
            return
        role = ds.columns.get(d.field_name)
        if role is None:
            self.err(
                Code.E100,
                f"dataset `{d.source}` has no column `{d.field_name}`",
                d.span,
                help=self._suggest(d.field_name, list(ds.columns)),
            )
            return
        if role is not Role.VALUE:
            self.err(
                Code.E102,
                f"`{d.source}.{d.field_name}` is a {role.value} column, not a value",
                d.span,
            )
            return
        if d.known_at is None:
            pubs = [c for c, r in ds.columns.items() if r is Role.PUBLICATION_TIME]
            self.err(
                Code.E007,
                f"data `{d.name}` does not say when its rows become known",
                d.span,
                notes=(
                    "without a publication time NICK cannot tell which rows existed at each bar",
                ),
                help=f"add `known_at({pubs[0]} + 1)`" if pubs else None,
                fix=Fix.replace("add `known_at`", d.span.end, f" known_at({pubs[0]} + 1)")
                if pubs
                else None,
            )
            return
        k = d.known_at
        krole = ds.columns.get(k.column)
        if krole is None:
            self.err(Code.E100, f"dataset `{d.source}` has no column `{k.column}`", k.span)
            return
        if krole is not Role.PUBLICATION_TIME:
            pubs = [c for c, r in ds.columns.items() if r is Role.PUBLICATION_TIME]
            self.err(
                Code.E007,
                f"`{k.column}` is {ds.event}, not when the numbers were published",
                k.span,
                "event time, not publication time",
                notes=(ds.why_late,),
                help=f"use `known_at({pubs[0]})`" if pubs else None,
                fix=Fix.replace(f"use `{pubs[0]}`", k.span, f"known_at({pubs[0]})")
                if pubs
                else None,
            )
            return
        if k.lag_bars < 0:
            self.err(
                Code.E002,
                "a negative publication lag makes data visible before it is published",
                k.span,
            )
            return
        stamp = Avail.at(-k.lag_bars, PUBLICATION_PHASE)
        reason = Reason(
            f"`{d.name}` rows are known after the close of their {k.column}"
            + (f" plus {k.lag_bars} bar(s)" if k.lag_bars else ""),
            d.span,
        )
        if not ds.point_in_time:
            if "restatements" in self.allowed.get(Code.E006, []):
                self.assumptions.append(
                    f"`{d.source}` holds revised values; restatements are assumed not to matter"
                )
            else:
                stamp = NEVER
                reason = Reason(
                    f"`{d.source}` stores values as revised today, not as first published",
                    d.span,
                    Code.E006,
                )
        self.data[d.name] = (d, stamp, reason)

    def declare_universe(self, u: A.Universe) -> None:
        info = self.env.info(u)
        if u.files:
            self.assumptions.append(self.own_prices(u))
        if info is None:
            self.err(
                Code.E100,
                f"unknown universe `{u.name}`",
                u.span,
                help=self._suggest(u.name, list(self.env.universes)),
            )
            return
        if info.point_in_time:
            self.membership = (
                MEMBERSHIP_STAMP,
                Reason(f"membership of {u.name} is announced in advance", u.span),
            )
            return
        if Code.E008 in self.allowed:
            self.assumptions.append(
                f"{u.name} has the same stocks on every past date (survivorship bias)"
                if u.files
                else f"{u.name} uses today's members for all past dates (survivorship bias)"
            )
            self.diags.add(
                Diagnostic(
                    Code.W001,
                    f"{u.name} "
                    + ("has the same stocks on" if u.files else "uses today's members for")
                    + " every past date",
                    u.span,
                    notes=(
                        "results will be biased upward by survivorship; this is reported with the results",
                    ),
                    severity=Severity.WARNING,
                )
            )
            self.membership = (
                MEMBERSHIP_STAMP,
                Reason("membership assumed (allow survivorship)", u.span),
            )
            return
        self.err(
            Code.E008,
            f"`{u.name}` doesn't say which stocks you could have picked on each past date"
            if u.files
            else f"universe `{u.name}` is today's member list, which is not known in the past",
            u.span,
            "survivorship bias",
            notes=(
                (
                    "if you chose these stocks today, the ones that shrank or closed down are "
                    "probably missing"
                )
                if u.files
                else (
                    "choosing stocks by whether they are in the index today uses knowledge of "
                    "which companies survived and grew"
                ),
            ),
            help=(MEMBERS_HELP if u.files else "use a point-in-time universe such as NIFTY50_PIT")
            + ", or write `allow survivorship` to accept and report the bias",
            fix=_change(u.span, "NIFTY50_PIT") if u.name == "NIFTY50" and not u.files else None,
        )
        self.membership = (MEMBERSHIP_STAMP, Reason("membership (error reported)", u.span))

    def own_prices(self, u: A.Universe) -> str:
        if "adjusted_prices" in self.allowed.get(Code.E006, []):
            return f"{u.name} has prices changed for later splits; assumed not to matter"
        known = [k for k in ("splits", "dividends") if u.file(k) is not None]
        missing = [k for k in ("splits", "dividends") if u.file(k) is None]
        out = f"{u.name} has the prices as they were traded, not changed for later splits"
        if known and missing:
            out += f"; no {missing[0]} are listed"
        elif missing:
            out += "; no splits or dividends are listed"
        return out

    def const_value(self, e: A.Expr) -> float | bool | None:
        match e:
            case A.Num(value=num):
                return float(num)
            case A.Bool(value=flag):
                return flag
            case A.Name(ident=ident) if ident in self.params:
                return self.params[ident]
            case A.Unary(op="-", operand=inner):
                neg = self.const_value(inner)
                return -neg if isinstance(neg, float) else None
            case A.Unary(op="not", operand=inner):
                truth = self.const_value(inner)
                return (not truth) if isinstance(truth, bool) else None
            case A.Binary(op=op, left=lhs, right=rhs) if op in ("+", "-", "*", "/", "**"):
                x, y = self.const_value(lhs), self.const_value(rhs)
                if not isinstance(x, float) or not isinstance(y, float):
                    return None
                if op == "**":
                    try:
                        r = x**y
                    except (OverflowError, ZeroDivisionError):
                        return None
                    return r if isinstance(r, float) else None
                if op == "+":
                    return x + y
                if op == "-":
                    return x - y
                if op == "*":
                    return x * y
                return x / y if y != 0 else None
        return None

    def signal_refs(self, e: A.Expr, shift: int, out: dict[str, int]) -> None:
        match e:
            case A.Name(ident=i):
                if i in self.signals:
                    out[i] = max(out.get(i, -_INF_SHIFT), shift)
                return
            case A.Lag(expr=x, k=k):
                kv = self.const_value(k)
                step = int(kv) if isinstance(kv, float) else 0
                self.signal_refs(x, shift - step, out)
                return
            case A.Call(fn=fn, args=args, kwargs=kw):
                b = BUILTINS.get(fn)
                extra = 0
                if b is not None:
                    extra = self._lead_of(b, args, dict(kw))
                for a in args:
                    self.signal_refs(a, min(_INF_SHIFT, shift + extra), out)
                for _, v in kw:
                    self.signal_refs(v, shift, out)
                return
        for c in A.children(e):
            self.signal_refs(c, shift, out)

    def _lead_of(self, b: Builtin, args: tuple[A.Expr, ...], kw: dict[str, A.Expr]) -> int:
        if b.timing in (Timing.FULL_SAMPLE, Timing.BACKFILL):
            return _INF_SHIFT
        if b.timing is Timing.LEAD and len(args) >= 2:
            v = self.const_value(args[1])
            return int(v) if isinstance(v, float) else 0
        if b.timing is Timing.WINDOW and "center" in kw and len(args) >= 2:
            c = self.const_value(kw["center"])
            n = self.const_value(args[1])
            if c is True and isinstance(n, float):
                return (int(n) - 1) // 2
        if b.timing is Timing.RESAMPLE and isinstance(kw.get("align"), A.Str):
            align = kw["align"]
            if isinstance(align, A.Str) and align.value == "start" and isinstance(args[1], A.Str):
                return PERIOD_MAX_BARS.get(args[1].value, 0) - 1
        return 0

    def check_cycles(self) -> set[str]:
        names = list(self.signals)
        idx = {n: i for i, n in enumerate(names)}
        neg = -(10**12)
        n = len(names)
        dist = [[neg] * n for _ in range(n)]
        for s in names:
            refs: dict[str, int] = {}
            self.signal_refs(self.signals[s].expr, 0, refs)
            for r, w in refs.items():
                dist[idx[s]][idx[r]] = max(dist[idx[s]][idx[r]], w)
        for k in range(n):
            for i in range(n):
                if dist[i][k] == neg:
                    continue
                for j in range(n):
                    if dist[k][j] == neg:
                        continue
                    w = min(_INF_SHIFT, dist[i][k] + dist[k][j])
                    dist[i][j] = max(dist[i][j], w)
        bad: set[str] = set()
        for s in names:
            w = dist[idx[s]][idx[s]]
            if w >= 0:
                bad.add(s)
                sig = self.signals[s]
                if w == 0:
                    self.err(
                        Code.E009,
                        f"signal `{s}` depends on its own value on the same bar",
                        sig.span,
                        "circular definition",
                        help=f"refer to the previous bar with `{s}[1]`",
                    )
                else:
                    self.err(
                        Code.E002,
                        f"signal `{s}` depends on its own future value",
                        sig.span,
                        "reads itself ahead",
                        help=f"refer only to past values such as `{s}[1]`",
                    )
        return bad

    def infer_signals(self, bad: set[str]) -> None:
        for s in self.signals:
            self.stamps[s] = Timed(Ty.NUM, ALWAYS, Reason(f"`{s}`", self.signals[s].span))
        limit = len(self.signals) + 2
        for _ in range(limit):
            changed = False
            for s, sig in self.signals.items():
                if s in bad:
                    t = Timed(Ty.NUM, NEVER, Reason(f"`{s}` is circular", sig.span, Code.E009))
                else:
                    t = self.signal_timed(sig)
                old = self.stamps[s]
                if t.stamp != old.stamp or t.ty != old.ty:
                    changed = True
                self.stamps[s] = t
            if not changed:
                break
        self._report = True
        for s, sig in self.signals.items():
            if s in bad:
                continue
            t = self.signal_timed(sig)
            self.stamps[s] = t
            if sig.declared is not None and t.stamp > sig.declared:
                root = t.reason.root()
                self.err(
                    Code.E005,
                    f"`{s}` is declared known at {sig.declared}, but it is known only at {t.stamp}",
                    sig.declared_span if sig.declared_span.line else sig.span,
                    f"declared {sig.declared}",
                    notes=(f"because of `{root.text}`",),
                    help=f"declare it as {t.stamp} or remove the annotation",
                    fix=_change(sig.declared_span, label)
                    if (label := annotation(t.stamp)) and sig.declared_span.line
                    else None,
                )

    def signal_timed(self, sig: A.Signal) -> Timed:
        t = self.timed(sig.expr)
        reason = Reason(f"signal `{sig.name}`", sig.span, None, t.reason)
        stamp = t.stamp
        if sig.declared is not None and sig.declared > stamp:
            stamp = sig.declared
            reason = Reason(
                f"signal `{sig.name}` is declared known at {sig.declared}", sig.declared_span
            )
            return Timed(t.ty, stamp, reason, t.const)
        return Timed(t.ty, stamp, reason, t.const, t.lead)

    def timed(self, e: A.Expr) -> Timed:
        match e:
            case A.Num(value=v):
                return Timed(Ty.NUM, ALWAYS, Reason("a constant", e.span), float(v))
            case A.Bool(value=b):
                return Timed(Ty.BOOL, ALWAYS, Reason("a constant", e.span), b)
            case A.Str(value=v):
                return Timed(Ty.STR, ALWAYS, Reason("a constant", e.span), v)
            case A.Name():
                return self.timed_name(e)
            case A.Lag():
                return self.timed_lag(e)
            case A.Call():
                return self.timed_call(e)
            case A.Of(expr=x, stock=s):
                t = self.timed(x)
                if self._report:
                    self.assumptions.append(
                        f"{s} was picked by name; NICK can't tell if you chose it knowing how it did"
                    )
                here = Reason(f"`{A.pretty(e)}`", e.span, None, t.reason)
                return Timed(t.ty, t.stamp, here, None, t.lead)
            case A.Unary(op=op, operand=x):
                t = self.timed(x)
                want = Ty.BOOL if op == "not" else Ty.NUM
                self.expect(t, want, x.span, f"operand of `{op}`")
                c = self.const_value(e)
                return Timed(want, t.stamp, t.reason, c, t.lead)
            case A.Binary(op=op, left=a, right=b):
                ta, tb = self.timed(a), self.timed(b)
                if op in ("and", "or"):
                    self.expect(ta, Ty.BOOL, a.span, f"left side of `{op}`")
                    self.expect(tb, Ty.BOOL, b.span, f"right side of `{op}`")
                    ty = Ty.BOOL
                elif op in ("<", "<=", ">", ">=", "==", "!="):
                    self.expect(ta, Ty.NUM, a.span, f"left side of `{op}`")
                    self.expect(tb, Ty.NUM, b.span, f"right side of `{op}`")
                    ty = Ty.BOOL
                else:
                    self.expect(ta, Ty.NUM, a.span, f"left side of `{op}`")
                    self.expect(tb, Ty.NUM, b.span, f"right side of `{op}`")
                    ty = Ty.NUM
                stamp, reason = _join([ta, tb])
                return Timed(ty, stamp, reason or ta.reason, self.const_value(e), _lead([ta, tb]))
            case A.Cond(cond=c, then=a, other=b):
                tc, ta, tb = self.timed(c), self.timed(a), self.timed(b)
                self.expect(tc, Ty.BOOL, c.span, "condition of `if`")
                if ta.ty != tb.ty and self._report:
                    self.err(Code.E102, "both branches of `if` must have the same type", e.span)
                stamp, reason = _join([tc, ta, tb])
                return Timed(ta.ty, stamp, reason or tc.reason, None, _lead([tc, ta, tb]))
        raise TypeError(e)

    def expect(self, t: Timed, ty: Ty, span: A.Span, what: str) -> None:
        if t.ty != ty:
            help_ = None
            if ty is Ty.BOOL and t.ty is Ty.NUM:
                help_ = "compare it with something, such as `> 0`"
            elif ty is Ty.NUM and t.ty is Ty.BOOL:
                help_ = "to turn yes or no into a number, write `if(condition, 1, 0)`"
            self.expr_err(
                Code.E102, f"{what} must be a {ty.value}, found a {t.ty.value}", span, help=help_
            )

    def timed_name(self, e: A.Name) -> Timed:
        i = e.ident
        if i in self.signals:
            t = self.stamps[i]
            return Timed(t.ty, t.stamp, t.reason, t.const, t.lead)
        if i in self.params:
            v = self.params[i]
            return Timed(
                Ty.BOOL if isinstance(v, bool) else Ty.NUM,
                ALWAYS,
                Reason(f"parameter `{i}`", e.span),
                v,
            )
        if i in self.data:
            _, stamp, reason = self.data[i]
            return Timed(Ty.NUM, stamp, Reason(f"`{i}`", e.span, None, reason))
        if i in POSITION_VALUES:
            return self.timed_position(e)
        if i == A.LEFT_UNIVERSE:
            stamp, reason = self.membership
            return Timed(Ty.BOOL, stamp, Reason(f"`{i}`", e.span, None, reason))
        f = self.env.fields.get(i)
        if f is not None:
            if f.stamp.is_never:
                if "adjusted_prices" in self.allowed.get(Code.E006, []):
                    if self._report:
                        self.assumptions.append(
                            f"`{i}` is back-adjusted; adjustment leakage is assumed harmless"
                        )
                    return Timed(
                        Ty.NUM, Avail.at(0, Phase.CLOSE), Reason(f"`{i}` (allowed)", e.span)
                    )
                return Timed(
                    Ty.NUM, NEVER, Reason(f"`{i}`: {f.leak_reason}", e.span, Code.E006, expr=e)
                )
            return Timed(
                Ty.NUM,
                f.stamp,
                Reason(f"`{i}` is known at the {f.stamp.phase.label} of each bar", e.span),
            )
        guess = OTHER_FIELDS.get(i) or _closest(i, self._names_in_scope())
        if guess is None and i in BUILTINS:
            help_ = f"`{i}` is a function, so it needs brackets: `{call_shape(BUILTINS[i])}`"
        elif guess is not None:
            help_ = f"did you mean `{guess}`?"
        else:
            help_ = f"to make it, add `signal {i} = ...` or `int {i} = ...` to the strategy"
        self.expr_err(
            Code.E100,
            f"unknown name `{i}`",
            e.span,
            help=help_,
            fix=_change(e.span, guess) if guess else None,
        )
        return Timed(Ty.NUM, ALWAYS, Reason(f"`{i}` (unknown)", e.span))

    def timed_position(self, e: A.Name) -> Timed:
        i = e.ident
        r = self._rule
        if r is None or not r.action.startswith("exit"):
            where = "an entry rule" if r is not None else "a signal"
            self.expr_err(
                Code.E100,
                f"`{i}` doesn't exist in {where}: it is {POSITION_VALUES[i]}, "
                "which only exists once you own the stock",
                e.span,
                help="use it in an `exit` rule or inside `rule_when_holding { }`",
            )
            return Timed(Ty.NUM, ALWAYS, Reason(f"`{i}` (misplaced)", e.span))
        if self._report:
            self._used_position.add(i)
            if r.holding is not None and i not in r.holding:
                self.err(
                    Code.E105,
                    f"`{i}` is used but not listed in `rule_when_holding (...)`",
                    e.span,
                    help=f"add `{i}` to the list after `rule_when_holding`",
                )
        entries = [x for x in self.s.of_type(A.Rule) if x.action.startswith("enter")]
        # an order with a limit can fill at any time of the day
        fills = [
            Phase.SESSION if x.limit is not None and x.event.stamp.phase is Phase.OPEN
            else x.event.stamp.phase
            for x in entries
        ]  # fmt: skip
        stamp = max((Avail.at(0, phase) for phase in fills), default=ALWAYS)
        text = f"`{i}` is known once the entry fills"
        if i == "pnl":
            close = Avail.at(0, Phase.CLOSE)
            if close > stamp:
                stamp, text = close, "`pnl` uses the close of each bar"
        return Timed(Ty.NUM, stamp, Reason(f"{text} ({stamp})", e.span))

    def timed_lag(self, e: A.Lag) -> Timed:
        t = self.timed(e.expr)
        kv = self.const_value(e.k)
        if not isinstance(kv, float) or not kv.is_integer():
            self.expr_err(
                Code.E103,
                "a lag must be a whole number known at compile time",
                e.k.span,
                help="write how many bars ago: `x[1]` is yesterday, not `x[t-1]`"
                if any(isinstance(n, A.Name) and n.ident == "t" for n in A.walk(e.k))
                else "use a plain number or an `int` constant",
            )
            return t
        k = int(kv)
        if k < 0:
            stamp = t.stamp.shift(-k)
            reason = Reason(
                f"`{A.pretty(e)}` reads {-k} bar(s) ahead",
                e.span,
                Code.E002 if stamp > t.stamp else None,
                t.reason,
            )
            return Timed(t.ty, stamp, reason, None, t.lead - k)
        if k == 0:
            return t
        return Timed(
            t.ty,
            t.stamp.shift(-k),
            Reason(f"`{A.pretty(e)}` ({k} bar(s) ago)", e.span, None, t.reason),
            None,
            max(0, t.lead - k),
        )

    def unknown_function(self, e: A.Call) -> None:
        span = _word_span(e, e.fn)
        fix = None
        guess = OTHER_NAMES.get(e.fn.lower()) or _closest(e.fn, list(BUILTINS))
        if e.fn.lower() in LAG_FUNCTIONS and len(e.args) == 2:
            new = f"{A.pretty(e.args[0], 9)}[{A.pretty(e.args[1])}]"
            help_ = f"an older value is written with square brackets: `{new}`"
            step = self.const_value(e.args[1])
            if isinstance(step, float) and step > 0:
                fix = _change(e.span, new)
        elif e.fn in self._names_in_scope():
            help_ = f"`{e.fn}` is a value, not a function; for an older value write `{e.fn}[1]`"
        elif guess is not None:
            help_ = f"did you mean `{guess}`?"
            fix = _change(span, guess)
        else:
            help_ = "every function is listed at https://samarthpande1510.github.io/NICK/functions/find/"
        self.expr_err(Code.E100, f"unknown function `{e.fn}`", span, help=help_, fix=fix)

    def timed_call(self, e: A.Call) -> Timed:
        b = BUILTINS.get(e.fn)
        if b is None:
            self.unknown_function(e)
            for a in e.args:
                self.timed(a)
            return Timed(Ty.NUM, ALWAYS, Reason(f"`{e.fn}` (unknown)", e.span))

        if len(e.args) != len(b.args):
            self.expr_err(
                Code.E101,
                f"`{b.name}` takes {len(b.args)} argument(s), got {len(e.args)}",
                e.span,
                help=f"{call_shape(b)}: {b.doc[0].lower()}{b.doc[1:]}"
                if b.doc[1:2].islower()
                else f"{call_shape(b)}: {b.doc}",
            )
            return Timed(b.result, ALWAYS, Reason(f"`{b.name}` (bad call)", e.span))
        allowed_kw = dict(b.optional)
        kw: dict[str, A.Expr] = {}
        for k, v in e.kwargs:
            if k not in allowed_kw:
                options = " or ".join(f"`{o}`" for o in allowed_kw)
                self.expr_err(
                    Code.E101,
                    f"`{b.name}` has no option `{k}`",
                    v.span,
                    help=f"it has {options}" if options else "it has no options",
                )
            else:
                kw[k] = v

        series: list[Timed] = []
        consts: list[float | bool | str | None] = []
        for kind, a in zip(b.args, e.args, strict=True):
            t = self.timed(a)
            consts.append(self.const_value(a) if not isinstance(a, A.Str) else a.value)
            if kind is Arg.SERIES:
                self.expect(t, Ty.NUM, a.span, f"argument of `{b.name}`")
                series.append(t)
            elif kind is Arg.BOOL_SERIES:
                self.expect(t, Ty.BOOL, a.span, f"argument of `{b.name}`")
                series.append(t)
            elif kind in (Arg.WINDOW, Arg.BARS):
                cv = self.const_value(a)
                lo = 1 if kind is Arg.WINDOW else 0
                if not isinstance(cv, float) or not cv.is_integer():
                    self.expr_err(
                        Code.E103,
                        f"the {kind.value} of `{b.name}` must be a whole number known at compile time",
                        a.span,
                        help="use a plain number or an `int` constant",
                    )
                elif cv < lo:
                    self.expr_err(
                        Code.E106, f"the {kind.value} of `{b.name}` must be at least {lo}", a.span
                    )
            elif kind is Arg.CONST:
                if self.const_value(a) is None:
                    self.expr_err(
                        Code.E103, f"this argument of `{b.name}` must be a constant", a.span
                    )
            elif kind is Arg.PERIOD and not (isinstance(a, A.Str) and a.value in PERIOD_MAX_BARS):
                self.expr_err(Code.E106, 'period must be "W" or "M"', a.span)
            elif kind is Arg.HOW and not (isinstance(a, A.Str) and a.value in HOWS):
                self.expr_err(
                    Code.E106, f"aggregation must be one of {', '.join(sorted(HOWS))}", a.span
                )
        for k, v in kw.items():
            if k == "center" and not isinstance(self.const_value(v), bool):
                self.expr_err(Code.E106, "`center` must be true or false", v.span)
            if k == "align" and not (isinstance(v, A.Str) and v.value in ("end", "start")):
                self.expr_err(Code.E106, '`align` must be "end" or "start"', v.span)

        stamp, inner = _join(series)
        lead0 = _lead(series)
        inner = inner or Reason("constants", e.span)
        here = A.pretty(e)
        match b.timing:
            case Timing.POINTWISE | Timing.EXPANDING:
                return Timed(b.result, stamp, Reason(f"`{here}`", e.span, None, inner), None, lead0)
            case Timing.WINDOW:
                lead = self._lead_of(b, e.args, kw)
                if lead > 0:
                    return Timed(
                        b.result,
                        stamp.shift(lead),
                        Reason(
                            f"`{here}` is a centered window that reads {lead} bar(s) ahead",
                            e.span,
                            Code.E004,
                            inner,
                        ),
                        None,
                        lead0 + lead,
                    )
                return Timed(b.result, stamp, Reason(f"`{here}`", e.span, None, inner), None, lead0)
            case Timing.LEAD:
                kconst = consts[1]
                kk = int(kconst) if isinstance(kconst, float) else 0
                return Timed(
                    b.result,
                    stamp.shift(kk),
                    Reason(
                        f"`{here}` reads {kk} bar(s) ahead",
                        e.span,
                        Code.E002 if kk > 0 else None,
                        inner,
                    ),
                    None,
                    lead0 + kk,
                )
            case Timing.FULL_SAMPLE:
                return Timed(
                    b.result,
                    NEVER,
                    Reason(
                        f"`{here}` uses every bar in the data, including future ones",
                        e.span,
                        Code.E003,
                        expr=e,
                    ),
                )
            case Timing.BACKFILL:
                return Timed(
                    b.result,
                    NEVER,
                    Reason(
                        f"`{here}` fills gaps with values that arrive later",
                        e.span,
                        Code.E010,
                        expr=e,
                    ),
                )
            case Timing.CROSS_SECTION:
                mstamp, mreason = self.membership
                if mstamp > stamp:
                    return Timed(b.result, mstamp, Reason(f"`{here}`", e.span, None, mreason))
                return Timed(
                    b.result,
                    stamp,
                    Reason(f"`{here}` (same bar, across the universe)", e.span, None, inner),
                    None,
                    lead0,
                )
            case Timing.RESAMPLE:
                lead = self._lead_of(b, e.args, kw)
                if lead > 0:
                    return Timed(
                        b.result,
                        stamp.shift(lead),
                        Reason(
                            f"`{here}` gives every bar of a period the period's final value",
                            e.span,
                            Code.E011,
                            inner,
                        ),
                        None,
                        lead0 + lead,
                    )
                return Timed(b.result, stamp, Reason(f"`{here}`", e.span, None, inner), None, lead0)
        raise AssertionError(b.timing)

    def check_decisions(self) -> list[RuleInfo]:
        infos: list[RuleInfo] = []
        mstamp, mreason = self.membership
        for r in self.s.of_type(A.Rule):
            self._rule = r
            t = self.timed(r.cond)
            price = self.timed(r.limit) if r.limit is not None else None
            self._rule = None
            self.expect(t, Ty.BOOL, r.cond.span, "a rule's condition")
            stamp, reason = t.stamp, t.reason
            if mstamp > stamp:
                stamp, reason = mstamp, mreason
            lead = t.lead if stamp == t.stamp else 0
            known = stamp if price is None else stamp.join(price.stamp)
            infos.append(RuleInfo(r, known, r.event))
            self.decide(stamp, reason, r.event, r.cond, f"{r.title} rule", lead, r)
            if r.limit is not None and price is not None:
                self.expect(price, Ty.NUM, r.limit.span, "a limit price")
                self.decide(
                    price.stamp, price.reason, r.event, r.limit, "limit price", price.lead, r
                )
        for z in self.s.of_type(A.Size):
            self.check_size(z, infos)
        for b in self.s.of_type(A.Best):
            t = self.timed(b.expr)
            self.expect(t, Ty.NUM, b.expr.span, "a ranking")
            entry_events = [r.event for r in infos if r.rule.action.startswith("enter")]
            for ev in sorted(set(entry_events), key=lambda x: x.stamp)[:1]:
                self.decide(t.stamp, t.reason, ev, b.expr, "ranking")
        self.check_holding_lists()
        return infos

    def check_holding_lists(self) -> None:
        seen: set[A.Span] = set()
        for r in self.s.of_type(A.Rule):
            if r.holding is None or r.holding_span in seen:
                continue
            seen.add(r.holding_span)
            block = [x for x in self.s.of_type(A.Rule) if x.holding_span == r.holding_span]
            used: set[str] = set()
            for x in block:
                used |= {n.ident for e in x.exprs for n in A.walk(e) if isinstance(n, A.Name)}
            for name in r.holding:
                if name not in POSITION_VALUES:
                    self.err(
                        Code.E100,
                        f"`{name}` is not a position value",
                        r.holding_span,
                        help="the list may hold " + ", ".join(POSITION_VALUES),
                    )
                elif name not in used:
                    self.diags.add(
                        Diagnostic(
                            Code.W002,
                            f"`{name}` is listed in `rule_when_holding` but never used",
                            r.holding_span,
                            help=f"remove `{name}` from the list",
                            severity=Severity.WARNING,
                        )
                    )

    def decide(
        self,
        stamp: Avail,
        reason: Reason,
        event: ExecEvent,
        where: A.Expr,
        what: str,
        lead: int = 0,
        rule: A.Rule | None = None,
    ) -> None:
        if stamp.known_strictly_before(event.stamp):
            return
        root = reason.root()
        code = reason.root_code() or Code.E001
        if code in (Code.E002, Code.E004, Code.E011) and lead <= 0:
            code = Code.E001
            r: Reason | None = reason
            while r is not None and r.cause is not None:
                r = r.cause
            root = r or reason
        if code is Code.E009:
            return
        when = event.stamp
        notes = [
            f"the {what} executes at {when}; it may use only values known strictly before that",
            f"`{A.pretty(where)}` is known at {stamp}",
        ]
        chain = reason.chain()
        if len(chain) > 1:
            notes.append("because: " + " <- ".join(chain[:6]))
        help_text = self._fix_for(code, root, event, stamp)
        if code is Code.E001:
            span = where.span if where.span.line else root.span
            if root.span.line and root.span != span:
                notes.append(f"{root.text} (line {root.span.line}, column {root.span.col})")
        else:
            span = root.span if root.span.line else where.span
        label = {
            Code.E001: f"known at {stamp}",
            Code.E002: "reads the future",
            Code.E003: "uses the whole sample",
            Code.E004: "centered window",
            Code.E006: "not point-in-time",
            Code.E009: "circular",
            Code.E010: "fills from the future",
            Code.E011: "labels a period with its end",
        }.get(code, "")
        if code is Code.E001:
            msg = f"{what} uses a value that is not known until {stamp}"
        else:
            msg = f"{what} depends on {_CAUSE[code]}"
        fix = self._quick_fix(code, root, stamp, rule)
        self.err(code, msg, span, label, tuple(notes), help_text, fix)

    def _quick_fix(self, code: Code, root: Reason, stamp: Avail, rule: A.Rule | None) -> Fix | None:
        if code is Code.E001 and rule is not None and rule.event_span.line:
            later = [e.keyword for e in ExecEvent if stamp < e.stamp]
            if later:
                return Fix.replace(f"trade at `{later[0]}`", rule.event_span, later[0])
        e = root.expr
        if isinstance(e, A.Call) and e.fn in _PAST_VERSION:
            return self._rename(e.fn, _PAST_VERSION[e.fn], e.span.line)
        if isinstance(e, A.Name) and e.ident == "adj_close":
            return self._rename(e.ident, "close", e.span.line)
        return None

    def _rename(self, old: str, new: str, line: int) -> Fix:
        """Changes every `old` on the line, since one left over would be the same mistake."""
        exprs = [x.expr for x in self.s.of_type(A.Signal)]
        exprs += [x.expr for x in self.s.of_type(A.Best)]
        exprs += [e for r in self.s.of_type(A.Rule) for e in r.exprs]
        exprs += [z.weight for z in self.s.of_type(A.Size) if z.weight is not None]
        spans = {
            _word_span(n, old)
            for e in exprs
            for n in A.walk(e)
            if n.span.line == line and old == getattr(n, "fn", getattr(n, "ident", None))
        }
        edits = sorted(spans, key=lambda x: x.col)
        return Fix(f"change to `{new}`", tuple(Edit(x, new) for x in edits))

    def _fix_for(self, code: Code, root: Reason, event: ExecEvent, stamp: Avail) -> str | None:
        if code is Code.E001:
            later = [e.keyword for e in ExecEvent if stamp < e.stamp]
            alt = f"execute_at price({later[0]})" if later else None
            return (
                f"{alt}, or lag the signal by one bar with [1]"
                if alt
                else "lag the signal with [1]"
            )
        if code is Code.E003:
            if isinstance(root.expr, A.Call) and root.expr.fn in ("slope", "two_sided_ema"):
                return BUILTINS[root.expr.fn].fix
            return "use a rolling (rolling_zscore, sma, rolling_std) or expanding version instead"
        if code is Code.E004:
            return "remove `center=true`; a trailing window uses only past bars"
        if code is Code.E002:
            return "look back with x[k] instead of ahead"
        if code is Code.E010:
            return "use ffill(x), which carries the last known value forward"
        if code is Code.E011:
            return 'use align="end" (the default), which only uses completed periods'
        if code is Code.E006:
            if "back-adjusted" in root.text:
                return "use `close`, or write `allow adjusted_prices` to accept the bias"
            return "use point-in-time data, or write `allow restatements` to accept the bias"
        return None

    def check_size(self, z: A.Size, rules: list[RuleInfo]) -> None:
        v = self.const_value(z.count)
        if not isinstance(v, float) or not v.is_integer() or v < 1:
            self.err(
                Code.E103, "the number of stocks must be a whole number of at least 1", z.count.span
            )
        if z.weight is None:
            return
        t = self.timed(z.weight)
        self.expect(t, Ty.NUM, z.weight.span, "an allocation weight")
        entry_events = [r.event for r in rules if r.rule.action.startswith("enter")]
        for ev in sorted(set(entry_events), key=lambda x: x.stamp)[:1]:
            self.decide(t.stamp, t.reason, ev, z.weight, "allocation")

    def run(self) -> CheckResult:
        self.declare()
        bad = self.check_cycles()
        self.infer_signals(bad)
        rules = self.check_decisions()
        used: set[str] = set()
        for r in self.s.of_type(A.Rule):
            for e in r.exprs:
                self._collect_names(e, used)
        for z in self.s.of_type(A.Size):
            if z.weight is not None:
                self._collect_names(z.weight, used)
        for b in self.s.of_type(A.Best):
            self._collect_names(b.expr, used)
        frontier = list(used)
        while frontier:
            n = frontier.pop()
            if n in self.signals:
                refs: set[str] = set()
                self._collect_names(self.signals[n].expr, refs)
                for m in refs - used:
                    used.add(m)
                    frontier.append(m)
        for s, sig in self.signals.items():
            if s not in used:
                self.diags.add(
                    Diagnostic(
                        Code.W002,
                        f"signal `{s}` is never used by a rule",
                        sig.span,
                        severity=Severity.WARNING,
                    )
                )
        stamps = {k: v.stamp for k, v in self.stamps.items()}
        return CheckResult(
            self.s,
            sorted(
                self.diags.items,
                key=lambda d: (d.severity.value != "error", d.span.line, d.span.col),
            ),
            dict(self.params),
            stamps,
            rules,
            list(dict.fromkeys(self.assumptions)),
        )

    def _collect_names(self, e: A.Expr, out: set[str]) -> None:
        if isinstance(e, A.Name):
            out.add(e.ident)
        for c in A.children(e):
            self._collect_names(c, out)


def check(strategy: A.Strategy, env: Environment | None = None) -> CheckResult:
    return _Checker(strategy, env or Environment()).run()


@dataclass
class ProgramResult:
    program: A.Program
    diagnostics: list[Diagnostic]
    results: list[CheckResult]

    @property
    def all_diagnostics(self) -> list[Diagnostic]:
        out = list(self.diagnostics)
        for r in self.results:
            out.extend(r.diagnostics)
        return list(dict.fromkeys(out))

    @property
    def ok(self) -> bool:
        return not any(d.severity is Severity.ERROR for d in self.all_diagnostics)

    @property
    def errors(self) -> list[Diagnostic]:
        return [d for d in self.all_diagnostics if d.severity is Severity.ERROR]

    @property
    def assumptions(self) -> list[str]:
        return list(dict.fromkeys(a for r in self.results for a in r.assumptions))

    def render(self, source: str | None = None, filename: str = "<input>") -> str:
        return "\n\n".join(d.render(source, filename) for d in self.all_diagnostics)


def missing_lines(s: A.Strategy) -> list[Diagnostic]:
    """Lines a backtest can't be trusted without, so every strategy has to write them."""
    out: list[Diagnostic] = []
    sizes = s.of_type(A.Size)
    if not sizes:
        out.append(
            Diagnostic(
                Code.E105,
                f"`{s.name}` doesn't say how to split the money",
                s.span,
                help="add `allocate 10 stocks equally best by returns(close, 60)`",
            )
        )
    elif not s.of_type(A.Best):
        out.append(
            Diagnostic(
                Code.E105,
                "`allocate` needs `best by`",
                sizes[0].span,
                notes=("it decides which stocks to buy when more qualify than you have room for",),
                help="for example `allocate 10 stocks equally best by returns(close, 60)`",
            )
        )
    lines = [
        ("cost", "cost 0.1%", s.of_type(A.Cost)),
        ("cash earns", "cash earns 6%", s.of_type(A.CashEarns)),
    ]
    missing = [(name, line) for name, line, found in lines if not found]
    if missing:
        names = " and ".join(f"`{name}`" for name, _ in missing)
        block = "\n".join(["assume {", *("    " + line for _, line in missing), "}"])
        how = f"add this:\n{block}" if len(missing) == 2 else f"add `{missing[0][1]}` to `assume`"
        out.append(
            Diagnostic(
                Code.E105,
                f"`{s.name}` doesn't say {names}",
                s.span,
                notes=("a result without them isn't accurate; if it is nothing, write 0%",),
                help=how,
                fix=_add_to_assume(s, [line for _, line in missing]),
            )
        )
    return out


def _add_to_assume(s: A.Strategy, lines: list[str]) -> Fix | None:
    title = "add " + " and ".join(f"`{x}`" for x in lines)
    there: list[A.Cost | A.CashEarns] = [*s.of_type(A.Cost), *s.of_type(A.CashEarns)]
    if there:
        span = there[0].span
        return Fix.replace(title, span.end, "\n" + " " * (span.col - 1) + lines[0])
    others = (A.Impact, A.FillLimit, A.ShortCosts, A.Delisting)
    if s.block.line == 0 or any(isinstance(d, others) for d in s.decls):
        return None
    inner = " " * (s.block.col + 3)
    body = "".join(f"{inner}    {x}\n" for x in lines)
    brace = A.Span(s.block.end_line, s.block.end_col - 1, s.block.end_line, s.block.end_col - 1)
    return Fix.replace(title, brace, f"\n{inner}assume {{\n{body}{inner}}}\n")


def _own_file_errors(u: A.UniverseDef) -> list[Diagnostic]:
    out = []
    kinds: set[str] = set()
    for f in u.files:
        if f.kind in kinds:
            out.append(Diagnostic(Code.E104, f"`{f.kind}` is written twice", f.span))
        kinds.add(f.kind)
        if not f.path.strip():
            out.append(Diagnostic(Code.E106, f"`{f.kind}` needs a file name", f.span))
    if u.files and "prices" not in kinds:
        out.append(
            Diagnostic(
                Code.E105,
                f"universe `{u.name}` has no prices",
                u.span,
                help="add `prices(my_prices.csv)`",
            )
        )
    return out


def check_program(program: A.Program, env: Environment | None = None) -> ProgramResult:
    env = env or Environment()
    diags: list[Diagnostic] = []
    seen: dict[str, A.Span] = {}
    for u in program.universes:
        if u.name in seen:
            diags.append(Diagnostic(Code.E104, f"universe `{u.name}` is declared twice", u.span))
        seen[u.name] = u.span
        diags.extend(_own_file_errors(u))
    used = {s.on for s in program.strategies}
    for u in program.universes:
        if u.name not in used:
            diags.append(
                Diagnostic(
                    Code.W002,
                    f"universe `{u.name}` is not used by any strategy",
                    u.span,
                    severity=Severity.WARNING,
                )
            )
    names: set[str] = set()
    for s in program.strategies:
        if s.name in names:
            diags.append(Diagnostic(Code.E104, f"strategy `{s.name}` is declared twice", s.span))
        names.add(s.name)
    if not program.strategies:
        diags.append(
            Diagnostic(
                Code.E105,
                "file has no strategy",
                A.Span(1, 1, 1, 2),
                help="add `strategy name on universe { ... }`",
            )
        )
    results = [check(s, env) for s in program.strategies]
    for r in results:
        r.diagnostics[:0] = missing_lines(r.strategy)
        r.diagnostics.sort(key=lambda d: (d.severity.value != "error", d.span.line, d.span.col))
    return ProgramResult(program, diags, results)


__all__ = ["CheckResult", "ProgramResult", "RuleInfo", "check", "check_program", "join_all"]
