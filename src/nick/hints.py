"""Turn a parser failure into an error that says what to write instead."""

from __future__ import annotations

import difflib
import re
from collections.abc import Iterable

from lark import Lark, Token

from nick.ast import LEFT_UNIVERSE, Span
from nick.diagnostics import Code, Diagnostic, Edit, Fix

READABLE = {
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
    "COST_SIDE": "`buy` or `sell`",
    "PRICE": "`price(...)` with an execution event: open, close, next_open or next_close",
}

# the words inside terminals that are written as a pattern
_WORDS_IN = {
    "TYPE": ("int", "float", "bool"),
    "SIDE": ("long", "short"),
    "EVENT": ("open", "close", "next_open", "next_close"),
    "OWN_FILE": ("prices", "members", "splits", "dividends"),
    "COST_SIDE": ("buy", "sell"),
}

_SYMBOLS = {
    "&&": "and",
    "&": "and",
    "||": "or",
    "|": "or",
    "!": "not ",
    "^": "**",
    "\u2212": "-",
    "\u2013": "-",
    "\u00d7": "*",
    "\u2264": "<=",
    "\u2265": ">=",
    "\u2260": "!=",
}

_OTHER_STATEMENTS = {
    "buy": "entry long",
    "sell": "exit",
    "enter": "entry long",
    "param": "int",
    "params": "int",
    "let": "signal",
    "var": "signal",
    "def": "signal",
}

_ENTRY_OPTION = re.compile(r"on[\s_]+conflict[\s_]+(exit|entry)\b|add[\s_]*up[\s_]*to\b")

_OPEN = {"(": ")", "[": "]", "{": "}"}


def blank(source: str) -> str:
    """The source with comments and strings turned into spaces."""
    return re.sub(r'(#|//)[^\n]*|"[^"\n]*"', lambda m: re.sub(r"[^\n]", " ", m[0]), source)


def offset_of(source: str, line: int, col: int) -> int:
    pos = 0
    for _ in range(line - 1):
        pos = source.index("\n", pos) + 1
    return pos + col - 1


def span_at(source: str, start: int, end: int) -> Span:
    def place(i: int) -> tuple[int, int]:
        return source.count("\n", 0, i) + 1, i - source.rfind("\n", 0, i)

    return Span(*place(start), *place(end))


def unclosed(source: str, end: int) -> list[tuple[str, int]]:
    """Brackets that are open at `end`, outermost first."""
    stack: list[tuple[str, int]] = []
    for i, c in enumerate(blank(source)[:end]):
        if c in _OPEN:
            stack.append((c, i))
        elif stack and c == _OPEN[stack[-1][0]]:
            stack.pop()
    return stack


def _literal(lark: Lark, terminal: str) -> str | None:
    if terminal in READABLE:
        return None
    pattern = lark.get_terminal(terminal).pattern
    return pattern.value if pattern.type == "str" else None


def _expected(lark: Lark, accepts: Iterable[str]) -> str | None:
    names = sorted(accepts, key=lambda x: (x not in READABLE, x))
    words = []
    for x in names:
        if x == "$END":
            words.append("the end of the file")
            continue
        lit = _literal(lark, x)
        words.append(f"`{lit}`" if lit is not None else READABLE.get(x, x.lower()))
    words = list(dict.fromkeys(words))
    return "expected " + ", ".join(words) if 0 < len(words) <= 10 else None


def _keywords(lark: Lark, accepts: Iterable[str]) -> list[str]:
    out: list[str] = []
    for x in accepts:
        lit = _literal(lark, x) if x != "$END" else None
        out += _WORDS_IN.get(x, (lit,) if lit is not None and lit[0].isalpha() else ())
    return out


def closest(word: str, pool: Iterable[str]) -> str | None:
    pool = list(pool)
    if word.lower() in pool:
        return word.lower()
    found = difflib.get_close_matches(word.lower(), pool, n=1, cutoff=0.7)
    return found[0] if found else None


class Failure:
    """Where the parser stopped, and what it could have read there."""

    def __init__(
        self, source: str, lark: Lark, start: int, tok: Token | None, before: Token | None,
        accepts: set[str],
    ) -> None:  # fmt: skip
        self.source = source
        self.lark = lark
        self.start = start
        self.tok = tok
        self.before = before
        self.accepts = accepts
        self.at_end = tok is not None and tok.type == "$END"
        self.block_open = False

    @property
    def text(self) -> str:
        if self.tok is None:
            return self.source[self.start : self.start + 1]
        return "" if self.at_end else str(self.tok)

    def _span(self, start: int, end: int) -> Span:
        return span_at(self.source, start, end)

    def _error(
        self,
        msg: str,
        help: str | None = None,
        fix: Fix | None = None,
        span: Span | None = None,
        label: str = "here",
        code: Code = Code.E106,
    ) -> Diagnostic:
        here = self._span(self.start, self.start + max(1, len(self.text)))
        return Diagnostic(code, msg, span or here, label, help=help, fix=fix)

    def _gap(self) -> Span:
        """The spot right after the last good token."""
        end = (self.before.end_pos if self.before is not None else 0) or 0
        return self._span(end, end)

    def _insert(self, title: str, text: str) -> Fix:
        return Fix(title, (Edit(self._gap(), text),))

    def _left_out(self, msg: str, help: str, fix: Fix) -> Diagnostic:
        """Points at the gap when the next word is only on a later line."""
        gap = self._gap()
        if self.tok is not None and gap.line < (self.tok.line or 0):
            return self._error(msg, help, fix, gap, "missing here")
        return self._error(msg, help, fix)

    def explain(self) -> Diagnostic:
        d = self._brackets() or (self._end() if self.at_end else None)
        if d is not None:
            return d
        for step in (
            self._entry_option, self._old_syntax, self._own_file, self._symbol, self._misspelled, self._misplaced,
            self._missing,
        ):  # fmt: skip
            d = step()
            if d is not None:
                return d
        return self._error(f"unexpected `{self.text}`", _expected(self.lark, self.accepts))

    def _end(self) -> Diagnostic:
        lines = self.source.splitlines() or [""]
        span = Span(len(lines), len(lines[-1]) + 1, len(lines), len(lines[-1]) + 2)
        return self._error("unexpected end of file", _expected(self.lark, self.accepts), span=span)

    def _brackets(self) -> Diagnostic | None:
        open_ = unclosed(self.source, self.start)
        if self.text in (")", "]", "}") and (not open_ or _OPEN[open_[-1][0]] != self.text):
            opener = {v: k for k, v in _OPEN.items()}[self.text]
            if not any(o == opener for o, _ in open_):
                spot = self._span(self.start, self.start + 1)
                fix = Fix.replace(f"remove `{self.text}`", spot, "")
                return self._error(
                    f"this `{self.text}` has no `{opener}` before it", f"remove it, or add the "
                    f"missing `{opener}`", fix,
                )  # fmt: skip
        if not open_:
            return None
        ch, at = open_[-1]
        need = {"(": "RPAR", "[": "RSQB", "{": "RBRACE"}[ch]
        if need not in self.accepts:
            return None
        starts_new = self.at_end or (
            self.tok is not None
            and self.tok.type not in ("NAME", "NUMBER", "STRING", "EQUAL", "FILE_NAME", "PCT_UNIT")
            and self.text[0].isalpha()
        )
        if ch == "{":
            starts_new = self.at_end or self.text in ("strategy", "universe")
        if self.text in (")", "]", "}") or starts_new:
            line = self.source.count("\n", 0, at) + 1
            close = _OPEN[ch]
            where = "" if ch == "{" and self.at_end else f" before `{self.text}`"
            if ch == "{":
                self.block_open = True
                nl = "" if self.source[: self.start].endswith("\n") else "\n"
                end = len(self.source) if self.at_end else self.start
                spot = self._span(end, end)
                text = f"{nl}}}\n" + ("" if self.at_end else "\n")
                fix = Fix.replace("add the missing `}`", spot, text)
            else:
                where = "" if self.at_end else where
                fix = self._insert(f"add the missing `{close}`", close)
            msg = f"the `{ch}` on line {line} is never closed"
            if self.at_end:
                msg = "unexpected end of file: " + msg
            return self._error(
                msg, f"add `{close}`{where}", fix, self._span(at, at + 1), "opened here"
            )
        return None

    def _old_syntax(self) -> Diagnostic | None:
        tok = self.text
        here = self._span(self.start, self.start + len(tok))
        if tok in ("next_open", "next_close", "open", "close") and self.accepts == {"PRICE"}:
            new = f"price({tok})"
            return self._error(
                "a trade time is now written `price(...)`",
                f"write `execute_at {new}`",
                Fix.replace(f"write `{new}`", here, new),
            )
        if tok == "limit" and self.accepts == {"PRICE"}:
            return self._error(
                "a limit goes inside `price(...)`",
                "write `execute_at price(next_open, limit = close * 0.98)`",
            )
        if tok == "limit" and self.before is not None and self.before.type == "RPAR":
            return self._error(
                "a limit goes inside `price(...)`",
                "write `price(next_open, limit = ...)`",
            )
        if self.accepts == {"LIMIT"}:
            return self._error(
                "the second part of `price(...)` is a limit",
                "write `price(next_open, limit = close * 0.98)`",
            )
        if self.accepts == {"STRING"} and self.tok is not None and self.tok.type == "NAME":
            return self._error(
                "a stock's name goes in double quotes",
                f'write `of "{tok}"`',
                Fix.replace(f'write `"{tok}"`', here, f'"{tok}"'),
            )
        if tok == "best":
            return self._error(
                "`best by` is now the end of the `allocate` line",
                "write `allocate 10 stocks equally best by <formula>`",
            )
        if tok == "cash" and "INTEREST" in self.accepts:
            m = re.compile(r"cash\s+earns\b").match(self.source, self.start)
            if m:
                return self._error(
                    "`cash earns` is now written `interest`",
                    "write `interest 6%`",
                    Fix.replace("write `interest`", self._span(*m.span()), "interest"),
                )
        if tok == "execute":
            m = re.compile(r"execute\s+at\b").match(self.source, self.start)
            fix = None
            if m:
                fix = Fix.replace("write `execute_at`", self._span(*m.span()), "execute_at")
            return self._error(
                "`execute at` is now written `execute_at`",
                "write `execute_at price(next_open)` (one word, joined by _)",
                fix,
            )
        return None

    def _entry_option(self) -> Diagnostic | None:
        """`add_upto` and `on_conflict_exit` in the wrong place, or in their old spelling."""
        m = _ENTRY_OPTION.match(self.source, self.start)
        if m is None or not {"ADD_UPTO", "EXIT"} & self.accepts:
            return None
        new = f"on_conflict_{m[1]}" if m[1] else "add_upto"
        old = " ".join(m[0].split())
        whole = new if m[1] else "add_upto 3 times"
        if "ADD_UPTO" in self.accepts:
            return self._error(
                f"`{old}` is now written `{new}`",
                f"write `{whole}`",
                Fix.replace(f"write `{new}`", self._span(*m.span()), new),
            )
        return self._error(
            f"`{new}` goes at the end of an `entry` line",
            f"write `entry long when ... execute_at price(next_open) {whole}`",
            self._move_to_entries(m, new),
        )

    def _move_to_entries(self, m: re.Match[str], new: str) -> Fix | None:
        clean = blank(self.source)
        end, text = m.end(), new
        if not m[1]:
            times = re.compile(r"[^\n]*?\btimes\b").match(clean, end)
            if times is None:
                return None
            end, text = times.end(), new + self.source[end : times.end()]
        blocks = [x.start() for x in re.finditer(r"\b(?:strategy|universe)\b", clean)]
        begin = max((b for b in blocks if b < m.start()), default=0)
        stop = min((b for b in blocks if b > m.start()), default=len(clean))
        edits = []
        for e in re.compile(r"\bentry\s+(?:long|short)\b").finditer(clean, begin, stop):
            at = re.compile(r"execute_at\s+price\s*\(").search(clean, e.end(), stop)
            if at is None:
                return None
            depth, i = 1, at.end()
            while depth and i < stop:
                depth += {"(": 1, ")": -1}.get(clean[i], 0)
                i += 1
            edits.append(Edit(self._span(i, i), " " + text))
        if not edits:
            return None
        # take the whole line away if nothing else is on it
        a = clean.rfind("\n", 0, m.start()) + 1
        z = clean.find("\n", end)
        alone = z != -1 and not (self.source[a : m.start()] + self.source[end:z]).strip()
        spot = self._span(a, z + 1) if alone else self._span(m.start(), end)
        title = f"move `{new}` to the entry line" + ("s" if len(edits) > 1 else "")
        return Fix(title, (*edits, Edit(spot, "")))

    def _own_file(self) -> Diagnostic | None:
        """Hints for `universe name { prices(my.csv), members(who.csv) }`."""
        before, tok = self.before, self.text
        if before is None or self.tok is None:
            return None
        help_ = None
        if before.type == "OWN_FILE":
            help_ = f"put the file name in brackets: `{before}(my_file.csv)`"
        elif before.type == "FILE_NAME" and self.accepts == {"RPAR"}:
            help_ = "a file name with a space or a bracket goes in double quotes"
        elif tok == "(" and self.accepts == {"RBRACE"}:
            help_ = "for your own files write `prices(my_file.csv)`"
        elif self.tok.type == "OWN_FILE" and "COMMA" in self.accepts:
            fix = self._insert("add a comma", ",")
            return self._error(f"unexpected `{tok}`", "put a comma between the files", fix)
        return self._error(f"unexpected `{tok}`", help_) if help_ else None

    def _symbol(self) -> Diagnostic | None:
        rest = self.source[self.start : self.start + 2]
        for sym, word in _SYMBOLS.items():
            if rest.startswith(sym):
                after = self.source[self.start + len(sym) : self.start + len(sym) + 1]
                pad = " " if word.isalpha() and after.strip() else ""
                left = self.source[self.start - 1 : self.start]
                pre = " " if word.isalpha() and left.strip() else ""
                span = self._span(self.start, self.start + len(sym))
                word = word.strip()
                title = f"write `{word}`"
                new = pre + word + (" " if word == "not" and after.strip() else pad)
                return self._error(
                    f"NICK doesn't use `{sym}`",
                    f"write `{word}` instead",
                    Fix.replace(title, span, new),
                    span,
                )
        ch = rest[:1]
        span = self._span(self.start, self.start + 1)
        if ch == ";":
            return self._error(
                "lines in NICK don't end with `;`",
                "remove it",
                Fix.replace("remove `;`", span, ""),
                span,
            )
        if ch == "?":
            return self._error(
                "NICK doesn't use `?`", "write `if(condition, a, b)` to choose", span=span
            )
        if ch in ("'", "\u2018", "\u2019", "\u201c", "\u201d"):
            line = self.source[self.start :].split("\n", 1)[0]
            m = re.match(
                r"['\u2018\u2019\u201c\u201d]([^'\"\u2018\u2019\u201c\u201d]*)['\u2018\u2019\u201c\u201d]",
                line,
            )
            fix = None
            if m:
                whole = self._span(self.start, self.start + m.end())
                fix = Fix.replace("use straight double quotes", whole, f'"{m[1]}"')
            return self._error(
                "text goes in straight double quotes", 'for example `"W"`', fix, span
            )
        if ch == "%" and "NUMBER" not in self.accepts and "PCT_UNIT" not in self.accepts:
            return self._error(
                "`%` only works in lines such as `cost 0.1%`",
                "in a formula write the number itself: 5% is `0.05`",
            )
        if ch == "." and "NUMBER" in self.accepts:
            return self._error(
                "a number can't start with a dot",
                "put a 0 in front, as in `0.5`",
                Fix.replace("put a 0 in front", self._span(self.start, self.start), "0"),
            )
        if self.tok is None or self.tok.type == "FILE_NAME":
            if ch.isalnum() or ch == "_":
                return None
            return self._error(
                f"unexpected character `{ch}`", _expected(self.lark, self.accepts), span=span
            )
        return None

    def _misspelled(self) -> Diagnostic | None:
        if self.tok is None or self.tok.type not in ("NAME", "FILE_NAME"):
            return None
        word = self.text
        here = self._span(self.start, self.start + len(word))
        rest = self.source[self.start + len(word) :]
        words = _keywords(self.lark, self.accepts)
        starts = "signal" in words
        named = re.match(r"\s*=(?!=)", rest)
        if starts and named:
            spot = self._span(self.start, self.start)
            return self._error(
                f"`{word}` needs a word in front that says what it is",
                f"write `signal {word} = ...`, or `int {word} = ...` for a fixed number",
                Fix.replace(f"write `signal {word}`", spot, "signal "),
            )
        if starts and word.lower() in _OTHER_STATEMENTS:
            new = _OTHER_STATEMENTS[word.lower()]
            return self._error(
                f"unexpected `{word}`",
                f"in NICK this is written `{new}`",
                Fix.replace(f"write `{new}`", here, new),
            )
        guess = closest(word, words)
        if guess is None:
            return None
        return self._error(
            f"unexpected `{word}`",
            f"did you mean `{guess}`?",
            Fix.replace(f"change to `{guess}`", here, guess),
        )

    def _misplaced(self) -> Diagnostic | None:
        assert self.tok is not None
        kind, word = self.tok.type, self.text
        if "STRATEGY" in self.accepts:
            return self._error(
                f"`{word}` is outside a strategy",
                "put it between the `{` and `}` of `strategy name on universe { ... }`",
            )
        if self.accepts == {"NAME"} and re.fullmatch(r"[a-z_]+", word):
            return self._error(
                f"`{word}` is one of NICK's own words, so it can't be used as a name",
                f"choose another name, such as `my_{word}`",
            )
        if kind == "CMP_OP" and "ADD_OP" in self.accepts:
            return self._error(
                "comparisons can't be chained",
                "use `between(x, low, high)`, or two comparisons joined by `and`",
            )
        if kind == "EQUAL" and "CMP_OP" in self.accepts:
            here = self._span(self.start, self.start + 1)
            return self._error(
                "`=` gives something a name; it doesn't compare",
                "use `==` to ask if two values are equal",
                Fix.replace("write `==`", here, "=="),
            )
        return None

    def _missing(self) -> Diagnostic | None:
        assert self.tok is not None
        word, want = self.text, self.accepts
        if "EXECUTE_AT" in want and (word[0].isalpha() or word == "}"):
            leaving = str(self.before or "") == LEFT_UNIVERSE
            what = f"`{LEFT_UNIVERSE}`" if leaving else "this rule"
            line = LEFT_UNIVERSE if leaving else "... when <condition>"
            if self.tok.type in ("NAME", "NUMBER") and not leaving:
                return None
            add = "execute_at price(next_open)"
            return self._left_out(
                f"{what} needs a trade time before `{word}`",
                f"write `{line} {add}`",
                self._insert(f"add `{add}`", f" {add}"),
            )
        if want == {"SIDE"}:
            return self._left_out(
                f"`entry` needs `long` or `short` before `{word}`",
                "`long` earns when the price rises, `short` when it falls",
                self._insert("add `long`", " long"),
            )
        if "COMMA" in want and "RPAR" in want and self.tok.type in ("NAME", "NUMBER", "STRING"):
            return self._left_out(
                f"a comma is missing before `{word}`",
                "put `,` between the values in the brackets",
                self._insert("add the comma", ","),
            )
        lits = [x for x in (_literal(self.lark, t) for t in want) if x is not None]
        if want == {"PCT_UNIT"}:
            return self._left_out(
                f"`%` is missing before `{word}`",
                "every rate needs a unit: `0.1%`, or `10 bps`",
                self._insert("add `%`", "%"),
            )
        need = lits[0] if len(want) == 1 and lits else "=" if want == {"AT", "EQUAL"} else None
        if need is None or need in ("{", "}"):
            if need == "{":
                return self._error(
                    f"`{{` is missing before `{word}`",
                    "a block is written between `{` and `}`",
                )
            return None
        return self._left_out(
            f"`{need}` is missing before `{word}`",
            f"add `{need}`",
            self._insert(f"add `{need}`", need if need in "().," else f" {need}"),
        )


_STATEMENT = re.compile(
    r"\bcost\s+impact\b|\bfill\s+at\b|\bcash\s+earns\b|\binterest(?=\s+[\d.])"
    r"|\bshort\s+costs\b|\bdelisting\s+loses\b"
    r"|(?<!conflict )\b(?:strategy|universe|int|float|bool|allow|data|signal|entry|exit|rule_when_holding"
    r"|exit_when_leaving_universe|allocate|assume|cost)\b"
)


def bad_statement(source: str, at: int) -> tuple[int, int]:
    """The statement to skip after an error at `at`, so that the rest can still be read."""
    clean = blank(source)
    starts = [m.start() for m in _STATEMENT.finditer(clean)]
    line = clean.rfind("\n", 0, at) + 1
    if at in starts or clean[at : at + 1] == "}":
        begin = max((s for s in starts if s < at), default=at)
        return max(begin, clean.rfind("}", 0, at) + 1), at
    if clean[line:at].strip() == "" and not re.match(r"[<>=*/+\-)\],.]", clean[at:]):
        begin = at
    else:
        begin = max((s for s in starts if s < at), default=line)
    end = min((s for s in starts if s > at), default=len(clean))
    brace = re.compile(r"[{}]").search(clean, begin, end)
    if brace is None:
        return begin, end
    if brace[0] == "}":
        return begin, brace.start()
    depth = 0
    for i in range(brace.start(), len(clean)):
        depth += {"{": 1, "}": -1}.get(clean[i], 0)
        if depth == 0:
            return begin, i + 1
    return begin, len(clean)


def erase(source: str, start: int, end: int) -> str:
    return source[:start] + re.sub(r"[^\n]", " ", source[start:end]) + source[end:]
