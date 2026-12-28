"""Lay out a NICK file in the standard style, without changing what it says."""

from __future__ import annotations

import re
from dataclasses import dataclass

from lark import Token, Tree

from nick.parser import parse_tree

INDENT = "    "
_BLOCKS = {"assume", "holding"}
_CALLS = {"NAME", "PRICE", "KNOWN_AT", "OWN_FILE"}
_TIGHT_AFTER = {"LPAR", "LSQB", "AT", "DOT", "MINUS"}
_TIGHT_BEFORE = {"RPAR", "RSQB", "COMMA", "LSQB", "DOT"}


class FormatError(Exception):
    pass


@dataclass
class _Gap:
    """What was between two tokens: line breaks and comments."""

    newlines: int
    comments: list[tuple[int, str]]  # line breaks before it, text


def _gap(text: str) -> _Gap:
    comments = []
    last = 0
    for m in re.finditer(r"(#|//)[^\n]*", text):
        comments.append((text.count("\n", last, m.start()), m[0].rstrip()))
        last = m.end()
    return _Gap(text.count("\n", last), comments)


def _statement_starts(tree: Tree[Token]) -> tuple[set[int], set[int]]:
    """Where statements begin, and where the universe blocks are."""
    starts: set[int] = set()
    universes: set[int] = set()

    def statements(items: list[Tree[Token] | Token]) -> None:
        for d in items:
            if isinstance(d, Tree):
                starts.add(d.meta.start_pos)
                if str(d.data) in _BLOCKS:
                    statements([x for x in d.children if not _is(x, "holding_names")])

    for block in tree.children:
        assert isinstance(block, Tree)
        starts.add(block.meta.start_pos)
        if block.data == "strategy":
            statements(block.children[2:])
        else:
            universes.add(block.meta.start_pos)
    return starts, universes


def _is(x: Tree[Token] | Token, name: str) -> bool:
    return isinstance(x, Tree) and str(x.data) == name


def _space(prev: Token, cur: Token) -> bool:
    if prev.type in _TIGHT_AFTER or cur.type in _TIGHT_BEFORE:
        return False
    if cur.type == "LPAR":
        return prev.type not in _CALLS
    if cur.type == "PCT_UNIT":
        return str(cur) != "%"
    return "**" not in (str(prev), str(cur))


def _word(t: Token) -> str:
    return re.sub(r"\s+", " ", str(t)) if t.type == "_ON_CONFLICT" else str(t)


class _Writer:
    def __init__(self) -> None:
        self.lines: list[str] = []
        self.line = ""

    def end_line(self) -> None:
        if self.line.strip():
            self.lines.append(self.line.rstrip())
        self.line = ""

    def blank(self) -> None:
        self.end_line()
        if self.lines and self.lines[-1]:
            self.lines.append("")

    def comments(self, gap: _Gap, indent: str, blank_first: bool = True) -> None:
        for newlines, text in gap.comments:
            if newlines == 0 and self.line.strip():
                self.line = self.line.rstrip() + "  " + text
                self.end_line()
                continue
            self.end_line()
            if newlines > 1 and blank_first:
                self.blank()
            blank_first = True
            self.line = indent + text
            self.end_line()


def format_source(source: str) -> str:
    """The file in the standard style. Raises ParseError if it can't be read."""
    out = _layout(source)
    if _content(out) != _content(source):
        raise FormatError("the layout would have changed the file, so it was left alone")
    return out


def _content(source: str) -> list[str]:
    """Everything that matters: the tokens, and the comments between them."""
    _, tokens = parse_tree(source)
    out: list[str] = []
    pos = 0
    for t in tokens:
        out += [c for _, c in _gap(source[pos : t.start_pos]).comments]
        out.append(_word(t))
        pos = t.end_pos or 0
    return out + [c for _, c in _gap(source[pos:]).comments]


def _layout(source: str) -> str:
    tree, tokens = parse_tree(source)
    starts, universes = _statement_starts(tree)
    w = _Writer()
    level = 0  # open blocks
    in_universe = one_line = False
    prev: Token | None = None
    pos = 0
    for i, t in enumerate(tokens):
        gap = _gap(source[pos : t.start_pos])
        pos = t.end_pos or 0
        start = t.start_pos in starts
        opens = prev is not None and prev.type == "LBRACE"
        closes = t.type == "RBRACE"
        broken = gap.newlines > 0 or bool(gap.comments)
        if closes:
            level -= 1
        inside = level + (0 if start or closes else 1)
        if in_universe and opens:
            inside = level
        indent = INDENT * inside

        if start or closes or opens or (in_universe and level):
            on_same_line = one_line and not start and not gap.comments
            wants_break = start or not in_universe or opens or closes or broken
            if on_same_line:
                w.line += " " if prev is not None and _space(prev, t) else ""
            elif wants_break:
                new_strategy = level == 0 and start and t.type == "STRATEGY" and w.lines
                if new_strategy and gap.comments and gap.comments[0][0] > 0:
                    w.blank()
                w.comments(gap, INDENT * (level + (1 if closes else 0)), not opens)
                w.end_line()
                space = gap.newlines > 1 and not opens and not closes
                if space or (new_strategy and not gap.comments):
                    w.blank()
                w.line = INDENT * level
            else:
                w.line += " " if prev is not None and _space(prev, t) else ""
        elif broken:
            w.comments(gap, indent)
            w.end_line()
            w.line = indent
        elif prev is not None and _space(prev, t):
            w.line += " "
        w.line += _word(t)

        if t.type == "LBRACE":
            level += 1
            if in_universe:
                close = next(x for x in tokens[i:] if x.type == "RBRACE")
                text = source[t.start_pos : close.end_pos]
                one_line = "\n" not in text
        elif t.type == "RBRACE":
            in_universe = one_line = False
        if t.start_pos in universes:
            in_universe = True
        prev = t
    w.comments(_gap(source[pos:]), "")
    w.end_line()
    while w.lines and not w.lines[-1]:
        w.lines.pop()
    return "\n".join(_line_up(w.lines)) + "\n" if w.lines else ""


_NAMED = re.compile(r"(\s+)(signal|int|float|bool) (\w+)(?: (@\S+))? = (.*)")


def _line_up(lines: list[str]) -> list[str]:
    """Puts the `=` of neighbouring signals, or neighbouring constants, in one column."""
    out: list[str] = []
    group: list[re.Match[str]] = []

    def flush() -> None:
        names = max((len(m[2]) + len(m[3]) + 1 for m in group), default=0)
        labels = max((len(m[4] or "") for m in group), default=0)
        for m in group:
            left = f"{m[2]} {m[3]}".ljust(names)
            if labels:
                left += " " + (m[4] or "").ljust(labels)
            out.append(f"{m[1]}{left} = {m[5]}")
        group.clear()

    for line in lines:
        m = _NAMED.fullmatch(line)
        if group and (m is None or (m[2] == "signal") != (group[0][2] == "signal")):
            flush()
        if m is None:
            out.append(line)
        else:
            group.append(m)
    flush()
    return out
