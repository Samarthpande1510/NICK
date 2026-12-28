"""Parse NICK source into the AST."""

from __future__ import annotations

from dataclasses import replace
from functools import cache
from importlib.resources import files
from typing import Any

from lark import Lark, Token, Transformer, Tree, v_args
from lark.exceptions import UnexpectedCharacters, UnexpectedEOF, UnexpectedInput, UnexpectedToken

from nick import ast as A
from nick.avail import ANNOTATION_NAMES, ExecEvent
from nick.diagnostics import Code, Diagnostic


class ParseError(Exception):
    def __init__(self, diagnostic: Diagnostic) -> None:
        super().__init__(diagnostic.message)
        self.diagnostic = diagnostic


@cache
def _parser() -> Lark:
    grammar = files("nick").joinpath("nick.lark").read_text(encoding="utf-8")
    return Lark(grammar, parser="lalr", propagate_positions=True, maybe_placeholders=True)


def _span_tok(t: Token) -> A.Span:
    return A.Span(t.line or 0, t.column or 0, t.end_line or 0, t.end_column or 0)


def _span_meta(meta: Any) -> A.Span:
    if getattr(meta, "empty", True):
        return A.NOSPAN
    return A.Span(meta.line, meta.column, meta.end_line, meta.end_column)


class _Execute:
    def __init__(self, event: ExecEvent, span: A.Span) -> None:
        self.event = event
        self.span = span


class _KnownAt:
    def __init__(self, k: A.KnownAt) -> None:
        self.k = k


class _Assume:
    def __init__(self, decls: list[A.Decl], span: A.Span) -> None:
        self.decls = decls
        self.span = span


class _OldLine:
    def __init__(self, decl: A.Decl) -> None:
        self.decl = decl


@v_args(meta=True)
class _ToAst(Transformer[Token, A.Program]):
    def number(self, meta: Any, c: list[Token]) -> A.Expr:
        return A.Num(float(c[0]), _span_tok(c[0]))

    def true(self, meta: Any, c: list[Any]) -> A.Expr:
        return A.Bool(True, _span_meta(meta))

    def false(self, meta: Any, c: list[Any]) -> A.Expr:
        return A.Bool(False, _span_meta(meta))

    def string(self, meta: Any, c: list[Token]) -> A.Expr:
        return A.Str(str(c[0])[1:-1], _span_tok(c[0]))

    def name(self, meta: Any, c: list[Token]) -> A.Expr:
        return A.Name(str(c[0]), _span_tok(c[0]))

    def lag(self, meta: Any, c: list[Any]) -> A.Expr:
        return A.Lag(c[0], c[1], _span_meta(meta))

    def neg(self, meta: Any, c: list[Any]) -> A.Expr:
        x = c[0]
        if isinstance(x, A.Num):
            return A.Num(-x.value, _span_meta(meta))
        return A.Unary("-", x, _span_meta(meta))

    def not_(self, meta: Any, c: list[Any]) -> A.Expr:
        return A.Unary("not", c[0], _span_meta(meta))

    def _fold(self, meta: Any, c: list[Any]) -> A.Expr:
        out: A.Expr = c[0]
        i = 1
        while i < len(c):
            op, rhs = c[i], c[i + 1]
            out = A.Binary(str(op), out, rhs, out.span.merge(rhs.span))
            i += 2
        return out

    def _fold_kw(self, op: str, meta: Any, c: list[Any]) -> A.Expr:
        out: A.Expr = c[0]
        for rhs in c[1:]:
            out = A.Binary(op, out, rhs, out.span.merge(rhs.span))
        return out

    def or_expr(self, meta: Any, c: list[Any]) -> A.Expr:
        return self._fold_kw("or", meta, c)

    def and_expr(self, meta: Any, c: list[Any]) -> A.Expr:
        return self._fold_kw("and", meta, c)

    def cmp_expr(self, meta: Any, c: list[Any]) -> A.Expr:
        return self._fold(meta, c)

    def sum_expr(self, meta: Any, c: list[Any]) -> A.Expr:
        return self._fold(meta, c)

    def product(self, meta: Any, c: list[Any]) -> A.Expr:
        return self._fold(meta, c)

    def pow(self, meta: Any, c: list[Any]) -> A.Expr:
        return A.Binary("**", c[0], c[1], c[0].span.merge(c[1].span))

    def kwarg(self, meta: Any, c: list[Any]) -> tuple[str, A.Expr]:
        return (str(c[0]), c[1])

    def arguments(self, meta: Any, c: list[Any]) -> list[Any]:
        return list(c)

    def call(self, meta: Any, c: list[Any]) -> A.Expr:
        fn = str(c[0])
        raw = c[1] or []
        args: list[A.Expr] = []
        kwargs: list[tuple[str, A.Expr]] = []
        for a in raw:
            if isinstance(a, tuple):
                kwargs.append(a)
            else:
                if kwargs:
                    raise _Positional(a)
                args.append(a)
        span = _span_meta(meta)
        if fn == "if" and len(args) == 3 and not kwargs:
            return A.Cond(args[0], args[1], args[2], span)
        return A.Call(fn, tuple(args), tuple(kwargs), span)

    def own_file(self, meta: Any, c: list[Token]) -> A.OwnFile:
        return A.OwnFile(str(c[0]), str(c[1]).strip('"'), _span_meta(meta))

    def universe_def(self, meta: Any, c: list[Any]) -> A.UniverseDef:
        own = tuple(x for x in c[1:] if isinstance(x, A.OwnFile))
        if own:
            main = next((f for f in own if f.kind == "prices"), own[0])
            return A.UniverseDef(str(c[0]), main.path, _span_meta(meta), main.span, own)
        return A.UniverseDef(str(c[0]), str(c[1]), _span_meta(meta), _span_tok(c[1]))

    def constant(self, meta: Any, c: list[Any]) -> A.Param:
        return A.Param(str(c[1]), c[2], str(c[0]), _span_meta(meta))

    def allow(self, meta: Any, c: list[Token]) -> A.Decl:
        return A.Allow(str(c[0]), _span_meta(meta))

    def known_at(self, meta: Any, c: list[Any]) -> _KnownAt:
        lag = int(c[1]) if c[1] is not None else 0
        return _KnownAt(A.KnownAt(str(c[0]), lag, _span_meta(meta)))

    def data(self, meta: Any, c: list[Any]) -> A.Decl:
        k = c[3].k if c[3] is not None else None
        return A.Data(str(c[0]), str(c[1]), str(c[2]), k, _span_meta(meta))

    def annotation(self, meta: Any, c: list[Any]) -> tuple[Token, int, A.Span]:
        lag = int(c[1]) if c[1] is not None else 0
        return (c[0], lag, _span_meta(meta))

    def signal(self, meta: Any, c: list[Any]) -> A.Decl:
        name, ann, expr = str(c[0]), c[1], c[2]
        declared = None
        dspan = A.NOSPAN
        if ann is not None:
            tok, lag, dspan = ann
            base = ANNOTATION_NAMES.get(str(tok))
            if base is None:
                raise _BadAnnotation(tok)
            declared = base.shift(-lag)
        return A.Signal(name, expr, declared, dspan, _span_meta(meta))

    def execute(self, meta: Any, c: list[Token]) -> _Execute:
        return _Execute(ExecEvent.from_keyword(str(c[0])), _span_tok(c[0]))

    def entry(self, meta: Any, c: list[Any]) -> A.Decl:
        side, cond, ex = str(c[0]), c[1], c[2]
        return A.Rule(f"enter_{side}", cond, ex.event, ex.span, _span_meta(meta))

    def exit(self, meta: Any, c: list[Any]) -> A.Decl:
        side, cond, ex = c[0], c[1], c[2]
        action = f"exit_{side}" if side is not None else "exit"
        return A.Rule(action, cond, ex.event, ex.span, _span_meta(meta))

    def leaving(self, meta: Any, c: list[Any]) -> A.Decl:
        ex, span = c[0], _span_meta(meta)
        word = A.Span(span.line, span.col, span.line, span.col + len(A.LEFT_UNIVERSE))
        return A.Rule("exit", A.Name(A.LEFT_UNIVERSE, word), ex.event, ex.span, span)

    def holding_names(self, meta: Any, c: list[Token]) -> tuple[str, ...]:
        return tuple(str(x) for x in c)

    def holding(self, meta: Any, c: list[Any]) -> list[A.Decl]:
        names, rules = c[0], c[1:]
        span = _span_meta(meta)
        return [replace(r, in_holding=True, holding=names, holding_span=span) for r in rules]

    def rule(self, meta: Any, c: list[Any]) -> A.Decl:
        r: A.Decl = c[0]
        return r

    def allocate_by(self, meta: Any, c: list[Any]) -> list[A.Decl]:
        size = A.Size(c[0], c[1], _span_meta(meta))
        return [size, c[2]] if c[2] is not None else [size]

    def allocate_equally(self, meta: Any, c: list[Any]) -> list[A.Decl]:
        size = A.Size(c[0], None, _span_meta(meta))
        return [size, c[1]] if c[1] is not None else [size]

    def assume(self, meta: Any, c: list[Any]) -> _Assume:
        return _Assume(c, _span_meta(meta))

    def old_line(self, meta: Any, c: list[Any]) -> _OldLine:
        return _OldLine(c[0])

    def conflict_exit(self, meta: Any, c: list[Any]) -> A.Decl:
        return A.OnConflict("exit", _span_meta(meta))

    def conflict_entry(self, meta: Any, c: list[Any]) -> A.Decl:
        return A.OnConflict("entry", _span_meta(meta))

    def add_up_to(self, meta: Any, c: list[Any]) -> A.Decl:
        return A.AddUpTo(c[0], _span_meta(meta))

    def best(self, meta: Any, c: list[Any]) -> A.Decl:
        return A.Best(c[0], _span_meta(meta))

    def cost(self, meta: Any, c: list[Token | None]) -> A.Decl:
        name, num, unit, side = c
        return A.Cost(
            _fraction(num, unit),
            _span_meta(meta),
            str(name) if name is not None else "total",
            str(side) if side is not None else "both",
        )

    def impact(self, meta: Any, c: list[Token]) -> A.Decl:
        return A.Impact(_fraction(c[0], c[1]), _fraction(c[2], c[3]), _span_meta(meta))

    def fill_limit(self, meta: Any, c: list[Token]) -> A.Decl:
        return A.FillLimit(_fraction(*c), _span_meta(meta))

    def cash_earns(self, meta: Any, c: list[Token]) -> A.Decl:
        return A.CashEarns(_fraction(*c), _span_meta(meta))

    def short_costs(self, meta: Any, c: list[Token]) -> A.Decl:
        return A.ShortCosts(_fraction(*c), _span_meta(meta))

    def delisting(self, meta: Any, c: list[Token]) -> A.Decl:
        return A.Delisting(_fraction(*c), _span_meta(meta))

    def strategy(self, meta: Any, c: list[Any]) -> A.Strategy:
        decls: list[A.Decl] = []
        blocks = [d for d in c[2:] if isinstance(d, _Assume)]
        old = [d.decl for d in c[2:] if isinstance(d, _OldLine)]
        if old:
            raise _OutsideAssume(old, [d for b in blocks for d in b.decls])
        if len(blocks) > 1:
            raise _TwoBlocks(blocks[1].span)
        for d in c[2:]:
            if isinstance(d, _Assume):
                decls.extend(d.decls)
            elif isinstance(d, list):
                decls.extend(d)
            else:
                decls.append(d)
        return A.Strategy(str(c[0]), tuple(decls), _span_tok(c[0]), str(c[1]), _span_tok(c[1]))

    def start(self, meta: Any, c: list[Any]) -> A.Program:
        unis = tuple(b for b in c if isinstance(b, A.UniverseDef))
        bases = {u.name: u for u in unis}
        strats = []
        for s in c:
            if isinstance(s, A.Strategy):
                u = bases.get(s.on)
                if u is not None:
                    s = A.Strategy(
                        s.name,
                        (A.Universe(u.base, u.base_span, u.files), *s.decls),
                        s.span,
                        s.on,
                        s.on_span,
                    )
                strats.append(s)
        return A.Program(unis, tuple(strats))


def _fraction(num: Any, unit: Any) -> float:
    return float(str(num)) / (100 if str(unit) == "%" else 10_000)


class _Positional(Exception):
    def __init__(self, expr: A.Expr) -> None:
        self.expr = expr


class _OutsideAssume(Exception):
    def __init__(self, old: list[A.Decl], inside: list[A.Decl]) -> None:
        self.old = old
        self.inside = inside


class _TwoBlocks(Exception):
    def __init__(self, span: A.Span) -> None:
        self.span = span


class _BadAnnotation(Exception):
    def __init__(self, tok: Token) -> None:
        self.tok = tok


_READABLE = {
    "OWN_FILE": "`prices(my_file.csv)`",
    "FILE_NAME": "a file name",
    "NAME": "a name",
    "NUMBER": "a number",
    "INT": "a whole number",
    "STRING": "a string",
    "EVENT": "an execution event (open, close, next_open, next_close)",
    "SIDE": "long or short",
    "PCT_UNIT": "% or bps",
    "TYPE": "`int`, `float` or `bool`",
    "CMP_OP": "a comparison",
    "ADD_OP": "+ or -",
    "MUL_OP": "* or /",
    "LPAR": "(",
    "RPAR": ")",
    "LSQB": "[",
    "RSQB": "]",
    "COMMA": ",",
    "EQUAL": "=",
    "DOT": ".",
    "COLON": ":",
    "AT": "@",
    "PLUS": "+",
    "MINUS": "-",
    "EXECUTE_AT": "`execute_at ...`",
    "PRICE": "`price(...)` with an execution event: open, close, next_open or next_close",
    "WHEN": "`when`",
    "LBRACE": "{",
    "RBRACE": "}",
    "ON": "`on`",
    "STOCKS": "`stocks`",
    "BY": "`by`",
    "EQUALLY": "`equally`",
}


def _assume_block(e: _OutsideAssume, source: str) -> str:
    """The block to write instead, made from the lines already in the file."""
    lines = source.splitlines()
    decls = [*e.inside, *e.old]
    text = [lines[d.span.line - 1][d.span.col - 1 : d.span.end_col - 1] for d in decls]
    if not any(isinstance(d, A.Cost) for d in decls):
        text.insert(0, "cost 0.1%")
    if not any(isinstance(d, A.CashEarns) for d in decls):
        text.append("cash earns 6%")
    return "\n".join(["assume {", *("    " + t for t in text), "}"])


def _expected(e: UnexpectedInput) -> str:
    exp = sorted(getattr(e, "expected", None) or getattr(e, "allowed", None) or [])
    exp = sorted(exp, key=lambda x: (x not in _READABLE or len(x) <= 2, x))
    words = []
    for x in exp:
        if x in _READABLE:
            words.append(_READABLE[x])
        elif x.isupper() and x.replace("_", "").isalpha():
            words.append(f"`{x.lower()}`")
        else:
            words.append(x)
    words = list(dict.fromkeys(words))
    if not words:
        return ""
    if len(words) > 6:
        return "expected " + ", ".join(words[:6]) + ", ..."
    return "expected " + ", ".join(words)


def _own_file_help(e: UnexpectedToken) -> str | None:
    """Hints for `universe name { prices(my.csv), members(who.csv) }`."""
    want = set(e.expected or ())
    before = e.token_history[-1] if e.token_history else None
    if before is None:
        return None
    if before.type == "OWN_FILE":
        return f"put the file name in brackets: `{before}(my_file.csv)`"
    if before.type == "FILE_NAME" and want == {"RPAR"}:
        return "a file name with a space or a bracket goes in double quotes"
    if e.token.type == "LPAR" and want == {"RBRACE"}:
        return "for your own files write `prices(my_file.csv)`"
    if e.token.type == "OWN_FILE" and "COMMA" in want:
        return "put a comma between the files"
    return None


def parse_one(source: str) -> A.Strategy:
    return parse(source).strategy()


def parse(source: str) -> A.Program:
    try:
        tree: Tree[Token] = _parser().parse(source)
        return _ToAst().transform(tree)
    except UnexpectedEOF as e:
        lines = source.splitlines() or [""]
        span = A.Span(len(lines), len(lines[-1]) + 1, len(lines), len(lines[-1]) + 2)
        raise ParseError(
            Diagnostic(Code.E106, "unexpected end of file", span, "here", help=_expected(e) or None)
        ) from None
    except UnexpectedToken as e:
        tok = e.token
        if tok.type == "$END":
            lines = source.splitlines() or [""]
            span = A.Span(len(lines), len(lines[-1]) + 1, len(lines), len(lines[-1]) + 2)
            msg = "unexpected end of file"
        elif str(tok) in ("next_open", "next_close", "open", "close") and "PRICE" in (
            e.expected or ()
        ):
            raise ParseError(
                Diagnostic(
                    Code.E106,
                    "a trade time is now written `price(...)`",
                    _span_tok(tok),
                    "here",
                    help=f"write `execute_at price({tok})`",
                )
            ) from None
        elif help_ := _own_file_help(e):
            raise ParseError(
                Diagnostic(Code.E106, f"unexpected `{tok}`", _span_tok(tok), "here", help=help_)
            ) from None
        elif tok.type == "FILE_NAME":
            span = _span_tok(tok)
            span = A.Span(span.line, span.col, span.line, span.col + 1)
            msg = f"unexpected character `{str(tok)[0]}`"
        elif str(tok) == "best":
            raise ParseError(
                Diagnostic(
                    Code.E106,
                    "`best by` is now the end of the `allocate` line",
                    _span_tok(tok),
                    "here",
                    help="write `allocate 10 stocks equally best by <formula>`",
                )
            ) from None
        elif str(tok) == "execute":
            raise ParseError(
                Diagnostic(
                    Code.E106,
                    "`execute at` is now written `execute_at`",
                    _span_tok(tok),
                    "here",
                    help="write `execute_at price(next_open)` (one word, joined by _)",
                )
            ) from None
        elif set(e.expected or ()) == {"EXECUTE_AT"}:
            before = e.token_history[-1] if e.token_history else ""
            leaving = str(before) == A.LEFT_UNIVERSE
            what = f"`{A.LEFT_UNIVERSE}`" if leaving else "this rule"
            line = A.LEFT_UNIVERSE if leaving else "... when <condition>"
            raise ParseError(
                Diagnostic(
                    Code.E106,
                    f"{what} needs a trade time before `{tok}`",
                    _span_tok(tok),
                    "here",
                    help=f"write `{line} execute_at price(next_open)`",
                )
            ) from None
        elif tok.type == "CMP_OP" and "NUMBER" not in (e.expected or ()):
            raise ParseError(
                Diagnostic(
                    Code.E106,
                    "comparisons can't be chained",
                    _span_tok(tok),
                    "here",
                    help="use `between(x, low, high)`, or two comparisons joined by `and`",
                )
            ) from None
        else:
            span = _span_tok(tok)
            msg = f"unexpected `{tok}`"
        raise ParseError(
            Diagnostic(Code.E106, msg, span, "here", help=_expected(e) or None)
        ) from None
    except UnexpectedCharacters as e:
        span = A.Span(e.line, e.column, e.line, e.column + 1)
        raise ParseError(
            Diagnostic(
                Code.E106,
                f"unexpected character `{e.char}`",
                span,
                "here",
                help=_expected(e) or None,
            )
        ) from None
    except Exception as e:
        inner = getattr(e, "orig_exc", e)
        if isinstance(inner, _Positional):
            raise ParseError(
                Diagnostic(
                    Code.E101,
                    "positional argument after a keyword argument",
                    inner.expr.span,
                    help="put positional arguments first",
                )
            ) from None
        if isinstance(inner, _OutsideAssume):
            raise ParseError(
                Diagnostic(
                    Code.E106,
                    "costs and cash now go inside an `assume` block",
                    inner.old[0].span,
                    "move this",
                    help="write this instead:\n" + _assume_block(inner, source),
                )
            ) from None
        if isinstance(inner, _TwoBlocks):
            raise ParseError(
                Diagnostic(
                    Code.E104,
                    "`assume` is written twice",
                    inner.span,
                    help="put everything in one `assume` block",
                )
            ) from None
        if isinstance(inner, _BadAnnotation):
            raise ParseError(
                Diagnostic(
                    Code.E106,
                    f"unknown availability `@{inner.tok}`",
                    _span_tok(inner.tok),
                    help="use one of: " + ", ".join("@" + n for n in ANNOTATION_NAMES),
                )
            ) from None
        raise
