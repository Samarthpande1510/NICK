"""Syntax tree for NICK strategies."""

from __future__ import annotations

from dataclasses import dataclass, field

from nick.avail import Avail, ExecEvent


@dataclass(frozen=True, slots=True)
class Span:
    line: int
    col: int
    end_line: int
    end_col: int

    @staticmethod
    def unknown() -> Span:
        return Span(0, 0, 0, 0)

    @property
    def end(self) -> Span:
        """The empty spot just after this span, for inserting text."""
        return Span(self.end_line, self.end_col, self.end_line, self.end_col)

    @property
    def start(self) -> Span:
        return Span(self.line, self.col, self.line, self.col)

    def merge(self, other: Span) -> Span:
        if self.line == 0:
            return other
        if other.line == 0:
            return self
        start = min((self.line, self.col), (other.line, other.col))
        end = max((self.end_line, self.end_col), (other.end_line, other.end_col))
        return Span(start[0], start[1], end[0], end[1])


NOSPAN = Span.unknown()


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
    value: str
    span: Span = field(default=NOSPAN, compare=False)


@dataclass(frozen=True, slots=True)
class Name:
    ident: str
    span: Span = field(default=NOSPAN, compare=False)


@dataclass(frozen=True, slots=True)
class Lag:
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
    op: str
    operand: Expr
    span: Span = field(default=NOSPAN, compare=False)


@dataclass(frozen=True, slots=True)
class Binary:
    op: str
    left: Expr
    right: Expr
    span: Span = field(default=NOSPAN, compare=False)


@dataclass(frozen=True, slots=True)
class Cond:
    cond: Expr
    then: Expr
    other: Expr
    span: Span = field(default=NOSPAN, compare=False)


@dataclass(frozen=True, slots=True)
class Of:
    """`expr of "STOCK"`: the value for one named stock, whichever stock is being looked at."""

    expr: Expr
    stock: str
    span: Span = field(default=NOSPAN, compare=False)


Expr = Num | Bool | Str | Name | Lag | Of | Call | Unary | Binary | Cond


@dataclass(frozen=True, slots=True)
class Param:
    name: str
    default: Expr
    type_name: str | None = None
    span: Span = field(default=NOSPAN, compare=False)


@dataclass(frozen=True, slots=True)
class Signal:
    name: str
    expr: Expr
    declared: Avail | None = None
    declared_span: Span = field(default=NOSPAN, compare=False)
    span: Span = field(default=NOSPAN, compare=False)
    name_span: Span = field(default=NOSPAN, compare=False)


@dataclass(frozen=True, slots=True)
class KnownAt:
    column: str
    lag_bars: int = 0
    span: Span = field(default=NOSPAN, compare=False)


@dataclass(frozen=True, slots=True)
class Data:
    name: str
    source: str
    field_name: str
    known_at: KnownAt | None
    span: Span = field(default=NOSPAN, compare=False)


@dataclass(frozen=True, slots=True)
class OwnFile:
    kind: str
    path: str
    span: Span = field(default=NOSPAN, compare=False)


@dataclass(frozen=True, slots=True)
class Universe:
    name: str
    span: Span = field(default=NOSPAN, compare=False)
    files: tuple[OwnFile, ...] = ()

    def file(self, kind: str) -> str | None:
        return next((f.path for f in self.files if f.kind == kind), None)


LEFT_UNIVERSE = "exit_when_leaving_universe"


@dataclass(frozen=True, slots=True)
class Rule:
    action: str
    cond: Expr
    event: ExecEvent
    event_span: Span = field(default=NOSPAN, compare=False)
    span: Span = field(default=NOSPAN, compare=False)
    in_holding: bool = False
    holding: tuple[str, ...] | None = None
    holding_span: Span = field(default=NOSPAN, compare=False)
    limit: Expr | None = None

    @property
    def exprs(self) -> tuple[Expr, ...]:
        return (self.cond,) if self.limit is None else (self.cond, self.limit)

    @property
    def on_leaving(self) -> bool:
        return isinstance(self.cond, Name) and self.cond.ident == LEFT_UNIVERSE

    @property
    def title(self) -> str:
        return "exit on leaving" if self.on_leaving else self.action.replace("_", " ")


@dataclass(frozen=True, slots=True)
class Size:
    count: Expr
    weight: Expr | None
    span: Span = field(default=NOSPAN, compare=False)


@dataclass(frozen=True, slots=True)
class Cost:
    fraction: float
    span: Span = field(default=NOSPAN, compare=False)
    name: str = "total"
    side: str = "both"


@dataclass(frozen=True, slots=True)
class Allow:
    what: str
    span: Span = field(default=NOSPAN, compare=False)


@dataclass(frozen=True, slots=True)
class OnConflict:
    winner: str
    span: Span = field(default=NOSPAN, compare=False)


@dataclass(frozen=True, slots=True)
class AddUpTo:
    times: Expr
    span: Span = field(default=NOSPAN, compare=False)


@dataclass(frozen=True, slots=True)
class Best:
    expr: Expr
    span: Span = field(default=NOSPAN, compare=False)


@dataclass(frozen=True, slots=True)
class Impact:
    fraction: float
    at: float
    span: Span = field(default=NOSPAN, compare=False)


@dataclass(frozen=True, slots=True)
class FillLimit:
    fraction: float
    span: Span = field(default=NOSPAN, compare=False)


@dataclass(frozen=True, slots=True)
class CashEarns:
    rate: float
    span: Span = field(default=NOSPAN, compare=False)


@dataclass(frozen=True, slots=True)
class ShortCosts:
    rate: float
    span: Span = field(default=NOSPAN, compare=False)


@dataclass(frozen=True, slots=True)
class Delisting:
    loss: float
    span: Span = field(default=NOSPAN, compare=False)


Decl = (
    Param
    | Signal
    | Data
    | Universe
    | Rule
    | Size
    | Cost
    | Impact
    | FillLimit
    | CashEarns
    | ShortCosts
    | Delisting
    | Allow
    | OnConflict
    | AddUpTo
    | Best
)


@dataclass(frozen=True, slots=True)
class Strategy:
    name: str
    decls: tuple[Decl, ...]
    span: Span = field(default=NOSPAN, compare=False)
    on: str = ""
    on_span: Span = field(default=NOSPAN, compare=False)
    block: Span = field(default=NOSPAN, compare=False)

    def of_type[T](self, cls: type[T]) -> list[T]:
        return [d for d in self.decls if isinstance(d, cls)]


@dataclass(frozen=True, slots=True)
class UniverseDef:
    name: str
    base: str
    span: Span = field(default=NOSPAN, compare=False)
    base_span: Span = field(default=NOSPAN, compare=False)
    files: tuple[OwnFile, ...] = ()


@dataclass(frozen=True, slots=True)
class Program:
    universes: tuple[UniverseDef, ...]
    strategies: tuple[Strategy, ...]

    def strategy(self, name: str | None = None) -> Strategy:
        if name is None:
            if len(self.strategies) != 1:
                raise ValueError(f"expected one strategy, found {len(self.strategies)}")
            return self.strategies[0]
        for s in self.strategies:
            if s.name == name:
                return s
        raise KeyError(name)


def children(e: Expr) -> tuple[Expr, ...]:
    match e:
        case Num() | Bool() | Str() | Name():
            return ()
        case Lag(expr=x, k=k):
            return (x, k)
        case Call(args=args, kwargs=kw):
            return tuple(args) + tuple(v for _, v in kw)
        case Unary(operand=x) | Of(expr=x):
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
    "**": 7,
}


def pretty(e: Expr, parent_prec: int = 0) -> str:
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
        case Of(expr=x, stock=s):
            return f'{pretty(x, 9)} of "{s}"'
        case Call(fn=f, args=args, kwargs=kw):
            parts = [pretty(a) for a in args] + [f"{k}={pretty(v)}" for k, v in kw]
            return f"{f}({', '.join(parts)})"
        case Unary(op=op, operand=x):
            sep = " " if op == "not" else ""
            return f"{op}{sep}{pretty(x, 8)}"
        case Binary(op=op, left=a, right=b):
            p = _PREC[op]
            if op == "**":
                s = f"{pretty(a, p + 1)} ** {pretty(b, p)}"
            else:
                s = f"{pretty(a, p)} {op} {pretty(b, p + 1)}"
            return f"({s})" if p < parent_prec else s
        case Cond(cond=c, then=a, other=b):
            return f"if({pretty(c)}, {pretty(a)}, {pretty(b)})"
    raise TypeError(e)


def walk(e: Expr) -> list[Expr]:
    out = [e]
    for c in children(e):
        out.extend(walk(c))
    return out
