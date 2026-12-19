"""The abstract syntax tree of a NICK strategy.

The tree is independent of the concrete syntax: every surface syntax that NICK
supports is parsed into these nodes, and the type checker, the reference
evaluator and (later) the compiler work only on them. This is the usual split
between concrete and abstract syntax (Aho, Lam, Sethi and Ullman, *Compilers*,
ch. 2; Nystrom, *Crafting Interpreters*, ch. 5).

All nodes are immutable and carry a :class:`Span` so that diagnostics can point
at the exact source text.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from nick.avail import Avail, ExecEvent


@dataclass(frozen=True, slots=True)
class Span:
    """A region of source text: 1-based line and column, end exclusive."""

    line: int
    col: int
    end_line: int
    end_col: int

    @staticmethod
    def unknown() -> Span:
        return Span(0, 0, 0, 0)

    def merge(self, other: Span) -> Span:
        if self.line == 0:
            return other
        if other.line == 0:
            return self
        start = min((self.line, self.col), (other.line, other.col))
        end = max((self.end_line, self.end_col), (other.end_line, other.end_col))
        return Span(start[0], start[1], end[0], end[1])


NOSPAN = Span.unknown()


# ---------------------------------------------------------------------------
# Expressions
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Num:
    value: float
    span: Span = field(default=NOSPAN, compare=False)


@dataclass(frozen=True, slots=True)
class Bool:
    value: bool
    span: Span = field(default=NOSPAN, compare=False)


@dataclass(frozen=True, slots=True)
class Str:
    """A string literal, used only for options such as ``resample(x, "W")``."""

    value: str
    span: Span = field(default=NOSPAN, compare=False)


@dataclass(frozen=True, slots=True)
class Name:
    """A reference to a market field (``close``), a signal, a parameter or a data series."""

    ident: str
    span: Span = field(default=NOSPAN, compare=False)


@dataclass(frozen=True, slots=True)
class Lag:
    """``expr[k]``: the value of ``expr`` ``k`` bars ago. Negative ``k`` reads the future."""

    expr: Expr
    k: Expr
    span: Span = field(default=NOSPAN, compare=False)


@dataclass(frozen=True, slots=True)
class Call:
    fn: str
    args: tuple[Expr, ...]
    kwargs: tuple[tuple[str, Expr], ...] = ()
    span: Span = field(default=NOSPAN, compare=False)


@dataclass(frozen=True, slots=True)
class Unary:
    op: str  # "-", "not"
    operand: Expr
    span: Span = field(default=NOSPAN, compare=False)


@dataclass(frozen=True, slots=True)
class Binary:
    op: str  # + - * / < <= > >= == != and or
    left: Expr
    right: Expr
    span: Span = field(default=NOSPAN, compare=False)


@dataclass(frozen=True, slots=True)
class Cond:
    """``if(c, a, b)`` / ``c ? a : b``."""

    cond: Expr
    then: Expr
    other: Expr
    span: Span = field(default=NOSPAN, compare=False)


Expr = Num | Bool | Str | Name | Lag | Call | Unary | Binary | Cond


# ---------------------------------------------------------------------------
# Declarations and statements
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Param:
    """A compile-time parameter. ``type_name`` is ``int``, ``float`` or ``bool`` if declared."""

    name: str
    default: Expr
    type_name: str | None = None
    span: Span = field(default=NOSPAN, compare=False)


@dataclass(frozen=True, slots=True)
class Signal:
    """``signal name = expr`` with an optional declared availability (``series<close>``)."""

    name: str
    expr: Expr
    declared: Avail | None = None
    declared_span: Span = field(default=NOSPAN, compare=False)
    span: Span = field(default=NOSPAN, compare=False)


@dataclass(frozen=True, slots=True)
class KnownAt:
    """When rows of an outside dataset become known: ``column + lag_bars`` at ``phase``."""

    column: str
    lag_bars: int = 0
    span: Span = field(default=NOSPAN, compare=False)


@dataclass(frozen=True, slots=True)
class Data:
    """``data eps = fundamentals.eps known_at(report_date + 1)``."""

    name: str
    source: str
    field_name: str
    known_at: KnownAt | None
    span: Span = field(default=NOSPAN, compare=False)


@dataclass(frozen=True, slots=True)
class Universe:
    name: str
    span: Span = field(default=NOSPAN, compare=False)


@dataclass(frozen=True, slots=True)
class Rule:
    """``enter long when cond`` / ``exit when cond``, executed at ``event``."""

    action: str  # "enter_long", "enter_short", "exit"
    cond: Expr
    event: ExecEvent
    event_span: Span = field(default=NOSPAN, compare=False)
    span: Span = field(default=NOSPAN, compare=False)


@dataclass(frozen=True, slots=True)
class Size:
    expr: Expr
    span: Span = field(default=NOSPAN, compare=False)


@dataclass(frozen=True, slots=True)
class Cost:
    fraction: float  # 0.001 for "0.1%"
    span: Span = field(default=NOSPAN, compare=False)


@dataclass(frozen=True, slots=True)
class Allow:
    """``allow survivorship;`` an explicit, reported assumption (like Rust's ``unsafe``)."""

    what: str
    span: Span = field(default=NOSPAN, compare=False)


Decl = Param | Signal | Data | Universe | Rule | Size | Cost | Allow


@dataclass(frozen=True, slots=True)
class Strategy:
    name: str
    decls: tuple[Decl, ...]
    span: Span = field(default=NOSPAN, compare=False)

    def of_type[T](self, cls: type[T]) -> list[T]:
        return [d for d in self.decls if isinstance(d, cls)]


def children(e: Expr) -> tuple[Expr, ...]:
    match e:
        case Num() | Bool() | Str() | Name():
            return ()
        case Lag(expr=x, k=k):
            return (x, k)
        case Call(args=args, kwargs=kw):
            return tuple(args) + tuple(v for _, v in kw)
        case Unary(operand=x):
            return (x,)
        case Binary(left=a, right=b):
            return (a, b)
        case Cond(cond=c, then=a, other=b):
            return (c, a, b)
    raise TypeError(e)


_PREC = {
    "or": 1,
    "and": 2,
    "==": 3,
    "!=": 3,
    "<": 4,
    "<=": 4,
    ">": 4,
    ">=": 4,
    "+": 5,
    "-": 5,
    "*": 6,
    "/": 6,
}


def pretty(e: Expr, parent_prec: int = 0) -> str:
    """Render an expression in a neutral, readable form for diagnostics."""
    match e:
        case Num(value=v):
            return str(int(v)) if float(v).is_integer() else repr(v)
        case Bool(value=v):
            return "true" if v else "false"
        case Str(value=v):
            return f'"{v}"'
        case Name(ident=i):
            return i
        case Lag(expr=x, k=k):
            return f"{pretty(x, 9)}[{pretty(k)}]"
        case Call(fn=f, args=args, kwargs=kw):
            parts = [pretty(a) for a in args] + [f"{k}={pretty(v)}" for k, v in kw]
            return f"{f}({', '.join(parts)})"
        case Unary(op=op, operand=x):
            sep = " " if op == "not" else ""
            return f"{op}{sep}{pretty(x, 8)}"
        case Binary(op=op, left=a, right=b):
            p = _PREC[op]
            s = f"{pretty(a, p)} {op} {pretty(b, p + 1)}"
            return f"({s})" if p < parent_prec else s
        case Cond(cond=c, then=a, other=b):
            return f"if({pretty(c)}, {pretty(a)}, {pretty(b)})"
    raise TypeError(e)
