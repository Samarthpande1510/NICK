"""The availability type checker.

This implements the static half of Fonseca (2026): every expression gets a type
(number or bool) and an availability stamp, and every trading decision must use
only values known strictly before it executes (Fonseca's T-Decide, with the
strict order explained in ``nick.avail``). The checker is syntax-independent; it
works on :mod:`nick.ast`.

Where NICK differs from Fonseca's checker:

* Built-ins are typed precisely (``nick.builtins``) instead of as opaque
  operations, so e.g. ``future(open, 1)`` is accepted for a trade at the next
  close, and ``future(close, 1)[1]`` is accepted anywhere.
* Errors are reported only at decision points (entry, exit and sizing rules),
  never at definitions, because a leaky signal that no trade uses is harmless.
  Each error is classified by its *root cause* (a lead, a full-sample statistic,
  a centered window...) and points at the expression that introduced it.
* Self-referential signals are allowed when every cycle steps back at least one
  bar (``s = s[1] * 0.9 + close``); stamps are then a least fixed point, found by
  Kleene iteration, and cycles that do not step back are rejected (E009).
"""

from __future__ import annotations

import difflib
from dataclasses import dataclass, field

from nick import ast as A
from nick.avail import ALWAYS, NEVER, Avail, ExecEvent, Phase, join_all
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
from nick.diagnostics import Code, Diagnostic, DiagnosticBag, Severity

ALLOWABLE = {
    "survivorship": Code.E008,
    "restatements": Code.E006,
    "adjusted_prices": Code.E006,
}

_INF_SHIFT = 10**6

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


# ---------------------------------------------------------------------------
# Provenance: why a value has the stamp it has
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Reason:
    """One step of the explanation of a stamp, newest step first."""

    text: str
    span: A.Span
    code: Code | None = None  # set when this step itself introduces a leak
    cause: Reason | None = None

    def root_code(self) -> Code | None:
        """The innermost leak-introducing step: the real culprit."""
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
        if found.code is None:  # pure timing: the deepest leaf is the culprit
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
    const: float | bool | str | None = None  # value, if known at compile time
    # Bars ahead still contributed by a lead-type leak (a lead, a centered window
    # or a start-aligned resample) after any later lags. If a later lag cancels it,
    # a remaining lateness is plain timing (E001), not a future read.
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


# ---------------------------------------------------------------------------
# Result
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# The checker
# ---------------------------------------------------------------------------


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
        self._report = False  # only the final pass reports expression errors

    # -- helpers --------------------------------------------------------------
    def err(
        self,
        code: Code,
        msg: str,
        span: A.Span,
        label: str = "",
        notes: tuple[str, ...] = (),
        help: str | None = None,
    ) -> None:
        self.diags.add(Diagnostic(code, msg, span, label, notes, help))

    def expr_err(
        self, code: Code, msg: str, span: A.Span, label: str = "", help: str | None = None
    ) -> None:
        if self._report:
            self.err(code, msg, span, label, help=help)

    def _suggest(self, name: str, pool: list[str]) -> str | None:
        m = difflib.get_close_matches(name, pool, n=1)
        return f"did you mean `{m[0]}`?" if m else None

    def _names_in_scope(self) -> list[str]:
        return [*self.signals, *self.params, *self.data, *self.env.fields]

    # -- pass 1: declarations ---------------------------------------------------
    def declare(self) -> None:
        seen: dict[str, A.Span] = {}

        def claim(name: str, span: A.Span) -> bool:
            if name in seen:
                self.err(Code.E104, f"`{name}` is defined twice", span, "redefined here")
                return False
            if name in self.env.fields or name in BUILTINS:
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
                self.err(
                    Code.E103, f"default of parameter `{p.name}` must be a constant", p.default.span
                )
                continue
            if p.type_name == "int" and (isinstance(v, bool) or not float(v).is_integer()):
                self.err(
                    Code.E102, f"parameter `{p.name}` is declared int but its value is {v}", p.span
                )
            if p.type_name == "bool" and not isinstance(v, bool):
                self.err(
                    Code.E102, f"parameter `{p.name}` is declared bool but its value is {v}", p.span
                )
            self.params[p.name] = v

        for dd in self.s.of_type(A.Data):
            if claim(dd.name, dd.span):
                self.declare_data(dd)

        universes = self.s.of_type(A.Universe)
        if not universes:
            self.err(
                Code.E105,
                "strategy has no `universe` declaration",
                self.s.span,
                help="add `universe NIFTY50_PIT`",
            )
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
        costs = self.s.of_type(A.Cost)
        for c in costs:
            if not (0 <= c.fraction < 1):
                self.err(Code.E106, "cost must be between 0% and 100%", c.span)
        for c in costs[1:]:
            self.err(Code.E104, "cost is declared twice", c.span)
        for z in self.s.of_type(A.Size)[1:]:
            self.err(Code.E104, "size is declared twice", z.span)

    def declare_data(self, d: A.Data) -> None:
        # Until the declaration is known to be valid, uses of the name are not reported
        # again (the declaration's own error is the one to fix).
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
                f"`{k.column}` is when the period ends, not when the numbers were published",
                k.span,
                "event time, not publication time",
                notes=(
                    (
                        "results for a quarter are published weeks after the quarter ends; "
                        "using the period end makes them visible too early"
                    ),
                ),
                help=f"use `known_at({pubs[0]})`" if pubs else None,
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
            if Code.E006 in self.allowed:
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
        info = self.env.universes.get(u.name)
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
                f"{u.name} uses today's members for all past dates (survivorship bias)"
            )
            self.diags.add(
                Diagnostic(
                    Code.W001,
                    f"{u.name} uses today's members for every past date",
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
            f"universe `{u.name}` is today's member list, which is not known in the past",
            u.span,
            "survivorship bias",
            notes=(
                (
                    "choosing stocks by whether they are in the index today uses knowledge of "
                    "which companies survived and grew"
                ),
            ),
            help="use a point-in-time universe such as NIFTY50_PIT, or write "
            "`allow survivorship` to accept and report the bias",
        )
        self.membership = (MEMBERSHIP_STAMP, Reason("membership (error reported)", u.span))

    # -- constants ----------------------------------------------------------------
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
            case A.Binary(op=op, left=lhs, right=rhs) if op in ("+", "-", "*", "/"):
                x, y = self.const_value(lhs), self.const_value(rhs)
                if not isinstance(x, float) or not isinstance(y, float):
                    return None
                if op == "+":
                    return x + y
                if op == "-":
                    return x - y
                if op == "*":
                    return x * y
                return x / y if y != 0 else None
        return None

    # -- pass 2: signal dependency graph ------------------------------------------
    def signal_refs(self, e: A.Expr, shift: int, out: dict[str, int]) -> None:
        """Collect, for each signal referenced, the furthest-ahead bar it is read at."""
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
        """How far ahead (in bars) a built-in reads its first argument."""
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
        """Reject cycles that do not step back at least one bar. Returns bad signals."""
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
        # Max-plus Floyd-Warshall; a non-negative diagonal entry is a bad cycle.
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

    # -- pass 3: stamps ------------------------------------------------------------
    def infer_signals(self, bad: set[str]) -> None:
        for s in self.signals:
            self.stamps[s] = Timed(Ty.NUM, ALWAYS, Reason(f"`{s}`", self.signals[s].span))
        # Kleene iteration from the bottom of the lattice. Cycles step back at least
        # one bar, so this converges in at most len(signals) + 1 rounds.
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
        # Final pass: now report expression errors with the settled stamps.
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
                )

    def signal_timed(self, sig: A.Signal) -> Timed:
        t = self.timed(sig.expr)
        reason = Reason(f"signal `{sig.name}`", sig.span, None, t.reason)
        stamp = t.stamp
        # A declared stamp later than the inferred one is a sound weakening: use it.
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
            self.expr_err(Code.E102, f"{what} must be a {ty.value}, found a {t.ty.value}", span)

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
        f = self.env.fields.get(i)
        if f is not None:
            if f.stamp.is_never:
                if Code.E006 in self.allowed:
                    if self._report:
                        self.assumptions.append(
                            f"`{i}` is back-adjusted; adjustment leakage is assumed harmless"
                        )
                    return Timed(
                        Ty.NUM, Avail.at(0, Phase.CLOSE), Reason(f"`{i}` (allowed)", e.span)
                    )
                return Timed(Ty.NUM, NEVER, Reason(f"`{i}`: {f.leak_reason}", e.span, Code.E006))
            return Timed(
                Ty.NUM,
                f.stamp,
                Reason(f"`{i}` is known at the {f.stamp.phase.label} of each bar", e.span),
            )
        self.expr_err(
            Code.E100, f"unknown name `{i}`", e.span, help=self._suggest(i, self._names_in_scope())
        )
        return Timed(Ty.NUM, ALWAYS, Reason(f"`{i}` (unknown)", e.span))

    def timed_lag(self, e: A.Lag) -> Timed:
        t = self.timed(e.expr)
        kv = self.const_value(e.k)
        if not isinstance(kv, float) or not kv.is_integer():
            self.expr_err(
                Code.E103,
                "a lag must be a whole number known at compile time",
                e.k.span,
                help="use a literal or a parameter",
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

    # -- calls ---------------------------------------------------------------
    def timed_call(self, e: A.Call) -> Timed:
        b = BUILTINS.get(e.fn)
        if b is None:
            if e.fn in ("equal_weight", "inverse_vol"):
                self.expr_err(Code.E102, f"`{e.fn}` can only be used in `size`", e.span)
            else:
                self.expr_err(
                    Code.E100,
                    f"unknown function `{e.fn}`",
                    e.span,
                    help=self._suggest(e.fn, list(BUILTINS)),
                )
            for a in e.args:
                self.timed(a)
            return Timed(Ty.NUM, ALWAYS, Reason(f"`{e.fn}` (unknown)", e.span))

        if len(e.args) != len(b.args):
            self.expr_err(
                Code.E101,
                f"`{b.name}` takes {len(b.args)} argument(s), got {len(e.args)}",
                e.span,
                help=f"{b.name}({', '.join(a.value for a in b.args)})",
            )
            return Timed(b.result, ALWAYS, Reason(f"`{b.name}` (bad call)", e.span))
        allowed_kw = dict(b.optional)
        kw: dict[str, A.Expr] = {}
        for k, v in e.kwargs:
            if k not in allowed_kw:
                self.expr_err(Code.E101, f"`{b.name}` has no option `{k}`", v.span)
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
                        help="use a literal or a parameter",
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
                    ),
                )
            case Timing.BACKFILL:
                return Timed(
                    b.result,
                    NEVER,
                    Reason(f"`{here}` fills gaps with values that arrive later", e.span, Code.E010),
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

    # -- pass 4: decisions (T-Decide) --------------------------------------------------
    def check_decisions(self) -> list[RuleInfo]:
        infos: list[RuleInfo] = []
        mstamp, mreason = self.membership
        for r in self.s.of_type(A.Rule):
            t = self.timed(r.cond)
            self.expect(t, Ty.BOOL, r.cond.span, "a rule's condition")
            stamp, reason = t.stamp, t.reason
            if mstamp > stamp:
                stamp, reason = mstamp, mreason
            lead = t.lead if stamp == t.stamp else 0
            infos.append(RuleInfo(r, stamp, r.event))
            self.decide(stamp, reason, r.event, r.cond, f"{r.action.replace('_', ' ')} rule", lead)
        for z in self.s.of_type(A.Size):
            self.check_size(z, infos)
        return infos

    def decide(
        self,
        stamp: Avail,
        reason: Reason,
        event: ExecEvent,
        where: A.Expr,
        what: str,
        lead: int = 0,
    ) -> None:
        if stamp.known_strictly_before(event.stamp):
            return
        root = reason.root()
        code = reason.root_code() or Code.E001
        if code in (Code.E002, Code.E004, Code.E011) and lead <= 0:
            # The future read was cancelled by a later lag; what is left is timing.
            code = Code.E001
            r: Reason | None = reason
            while r is not None and r.cause is not None:
                r = r.cause
            root = r or reason
        if code is Code.E009:
            return  # already reported at the definition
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
            # A timing error belongs to the decision; the leaf is explained in a note.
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
        self.err(code, msg, span, label, tuple(notes), help_text)

    def _fix_for(self, code: Code, root: Reason, event: ExecEvent, stamp: Avail) -> str | None:
        if code is Code.E001:
            later = [e.keyword for e in ExecEvent if stamp < e.stamp]
            alt = f"execute at {later[0]}" if later else None
            return (
                f"{alt}, or lag the signal by one bar with [1]"
                if alt
                else "lag the signal with [1]"
            )
        if code is Code.E003:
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
            return "use point-in-time data, or write `allow restatements` / `allow adjusted_prices` to accept the bias"
        return None

    def check_size(self, z: A.Size, rules: list[RuleInfo]) -> None:
        e = z.expr
        if not isinstance(e, A.Call) or e.fn not in ("equal_weight", "inverse_vol"):
            self.err(Code.E102, "size must be equal_weight(n) or inverse_vol(vol, n)", z.span)
            return
        kw = dict(e.kwargs)
        n_expr = kw.get("max_positions")
        args = list(e.args)
        if e.fn == "inverse_vol":
            if not args:
                self.err(Code.E101, "inverse_vol needs a volatility series", e.span)
                return
            vol = args.pop(0)
            t = self.timed(vol)
            self.expect(t, Ty.NUM, vol.span, "volatility")
            entry_events = [r.event for r in rules if r.rule.action.startswith("enter")]
            for ev in sorted(set(entry_events), key=lambda x: x.stamp)[:1]:
                self.decide(t.stamp, t.reason, ev, vol, "position size")
        if n_expr is None and args:
            n_expr = args.pop(0)
        if n_expr is None:
            self.err(Code.E101, f"{e.fn} needs max_positions", e.span)
            return
        v = self.const_value(n_expr)
        if not isinstance(v, float) or not v.is_integer() or v < 1:
            self.err(Code.E103, "max_positions must be a whole number of at least 1", n_expr.span)

    # -- driver ---------------------------------------------------------------------
    def run(self) -> CheckResult:
        self.declare()
        bad = self.check_cycles()
        self.infer_signals(bad)
        rules = self.check_decisions()
        used: set[str] = set()
        for r in self.s.of_type(A.Rule):
            self._collect_names(r.cond, used)
        for z in self.s.of_type(A.Size):
            self._collect_names(z.expr, used)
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
    """Type-check a strategy. ``result.ok`` is True iff it is look-ahead free."""
    return _Checker(strategy, env or Environment()).run()


__all__ = ["CheckResult", "RuleInfo", "check", "join_all"]
