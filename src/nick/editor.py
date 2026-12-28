"""What an editor needs to know about a NICK file: errors, hints, help and completions.

Lines and columns start at 1, like everywhere else in NICK. Nothing here reads files or prints,
so the language server and a web page can both use it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from nick import ast as A
from nick.avail import Avail
from nick.builtins import BUILTINS, Timing
from nick.catalog import DATASETS, MARKET_FIELDS, Environment
from nick.checker import POSITION_VALUES, ProgramResult, annotation, check_program
from nick.diagnostics import Diagnostic, docs_url
from nick.parser import parse_all
from nick.words import BLOCKS, EVENTS, KEYWORDS, PHRASES, arg_names, signature

_LEAKY = {Timing.LEAD, Timing.FULL_SAMPLE, Timing.BACKFILL}
_WORD = re.compile(r"@?[A-Za-z_][A-Za-z0-9_]*")


@dataclass(frozen=True)
class Hint:
    line: int
    col: int
    text: str
    tooltip: str


@dataclass(frozen=True)
class Completion:
    label: str
    kind: str  # function, field, name, keyword or block
    detail: str
    doc: str
    insert: str  # with ${1:x} for the parts to fill in


@dataclass(frozen=True)
class Symbol:
    name: str
    kind: str  # universe, strategy, constant, data or signal
    detail: str
    span: A.Span
    name_span: A.Span


@dataclass
class Document:
    """One version of a file, checked."""

    source: str
    program: A.Program | None
    result: ProgramResult | None
    diagnostics: list[Diagnostic]


def open_document(source: str) -> Document:
    program, broken = parse_all(source)
    result = check_program(program) if program is not None else None
    if broken or result is None:
        return Document(source, program, result, broken)
    return Document(source, program, result, result.all_diagnostics)


def as_dict(d: Diagnostic) -> dict[str, object]:
    return {
        "code": f"NICK-{d.code.name}",
        "severity": d.severity.value,
        "message": d.message,
        "line": d.span.line,
        "col": d.span.col,
        "end_line": d.span.end_line,
        "end_col": d.span.end_col,
        "label": d.label,
        "notes": list(d.notes),
        "help": d.help,
        "url": docs_url(d.code),
        "fix": None
        if d.fix is None
        else {
            "title": d.fix.title,
            "edits": [
                {
                    "line": e.span.line,
                    "col": e.span.col,
                    "end_line": e.span.end_line,
                    "end_col": e.span.end_col,
                    "new": e.new,
                }
                for e in d.fix.edits
            ],
        },
    }


def _when(stamp: Avail) -> str:
    return "never in real time" if stamp.is_never else str(stamp)


def hints(doc: Document) -> list[Hint]:
    """When each signal is known, and what each rule sees when it trades."""
    out: list[Hint] = []
    for res in doc.result.results if doc.result else []:
        for sig in res.strategy.of_type(A.Signal):
            stamp = res.signal_stamps.get(sig.name)
            if stamp is None or sig.declared is not None or not sig.name_span.line:
                continue
            label = annotation(stamp) or f"@{_when(stamp)}"
            end = sig.name_span.end
            out.append(Hint(end.line, end.col, label, f"`{sig.name}` is known at {_when(stamp)}."))
        for info in res.rules:
            end = info.rule.span.end
            if not end.line:
                continue
            ok = info.stamp.known_strictly_before(info.event.stamp)
            known, trades = _when(info.stamp), str(info.event.stamp)
            text = f"{'✓' if ok else '✗'} known {known}, trades {trades}"
            tip = f"This rule uses data known at {known}, and trades at {trades}." + (
                "" if ok else " It would trade before it knows."
            )
            out.append(Hint(end.line, end.col, text, tip))
    return out


def symbols(doc: Document) -> list[Symbol]:
    if doc.program is None:
        return []
    out = [
        Symbol(u.name, "universe", u.base, u.span, _name_span(doc.source, u.span, u.name))
        for u in doc.program.universes
    ]
    for s in doc.program.strategies:
        out.append(Symbol(s.name, "strategy", f"on {s.on}", s.block, s.span))
        for p in s.of_type(A.Param):
            at = _name_span(doc.source, p.span, p.name)
            detail = f"{p.type_name} = {A.pretty(p.default)}"
            out.append(Symbol(p.name, "constant", detail, p.span, at))
        for d in s.of_type(A.Data):
            at = _name_span(doc.source, d.span, d.name)
            out.append(Symbol(d.name, "data", f"{d.source}.{d.field_name}", d.span, at))
        for sig in s.of_type(A.Signal):
            out.append(Symbol(sig.name, "signal", A.pretty(sig.expr), sig.span, sig.name_span))
    return out


def _name_span(source: str, span: A.Span, name: str) -> A.Span:
    """`name` is the second word of the statement at `span`."""
    lines = source.split("\n")
    for n in range(span.line, span.end_line + 1):
        first = span.col - 1 if n == span.line else 0
        for m in _WORD.finditer(lines[n - 1], first):
            if m[0] == name and not (n == span.line and m.start() == first):
                return A.Span(n, m.start() + 1, n, m.end() + 1)
    return span


def _owner(doc: Document, line: int) -> A.Strategy | None:
    for s in doc.program.strategies if doc.program else ():
        if s.block.line <= line <= s.block.end_line:
            return s
    return None


def _in_scope(doc: Document, line: int) -> list[Symbol]:
    """Names that mean something on this line."""
    owner = _owner(doc, line)
    out = []
    for s in symbols(doc):
        if s.kind in ("universe", "strategy") or (
            owner is not None and owner.block.line <= s.span.line <= owner.block.end_line
        ):
            out.append(s)
    return out


def word_at(source: str, line: int, col: int) -> tuple[str, A.Span] | None:
    lines = source.split("\n")
    if not 0 < line <= len(lines):
        return None
    for m in _WORD.finditer(lines[line - 1]):
        if m.start() < col <= m.end() + 1:
            return m[0], A.Span(line, m.start() + 1, line, m.end() + 1)
    return None


def definition(doc: Document, line: int, col: int) -> A.Span | None:
    found = word_at(doc.source, line, col)
    if found is None:
        return None
    return next((s.name_span for s in _in_scope(doc, line) if s.name == found[0]), None)


def hover(doc: Document, line: int, col: int) -> tuple[str, A.Span] | None:
    """Help for the word at this place, in Markdown."""
    found = word_at(doc.source, line, col)
    if found is None:
        return None
    word, span = found
    text = doc.source.split("\n")[line - 1]
    if "#" in text[: span.col - 1] or "//" in text[: span.col - 1]:
        return None
    help_ = _about(doc, word, line, text[: span.col - 1], text[span.end_col - 1 :])
    return (help_, span) if help_ else None


def _phrase(word: str, before: str, after: str) -> str | None:
    for phrase in PHRASES:
        w = phrase.split(" ")
        if word not in w:
            continue
        i = w.index(word)
        left = "".join(rf"\b{x}\s+" for x in w[:i]) + "$"
        right = "".join(rf"\s+{x}\b" for x in w[i + 1 :])
        if re.search(left, before) and re.match(right, after):
            return phrase
    return None


def _about(doc: Document, word: str, line: int, before: str, after: str) -> str | None:
    for s in _in_scope(doc, line):
        if s.name == word:
            return _about_symbol(doc, s)
    if re.search(r"price\s*\(\s*$", before) and word in EVENTS:
        return f"**{word}**: trades at {EVENTS[word]} The rule may only use what is known before."
    if phrase := _phrase(word, before, after):
        return PHRASES[phrase]
    if b := BUILTINS.get(word):
        lines = [f"```nick\n{signature(b)}\n```", b.doc]
        if b.timing in _LEAKY:
            lines.append(
                "**Always a look-ahead error.**" + (f" Instead, {b.fix}." if b.fix else "")
            )
        return "\n\n".join(lines)
    if f := MARKET_FIELDS.get(word):
        known = f"**Not known in time.** {f.fix or ''}" if f.stamp.is_never else ""
        return f"**{word}**\n\n{f.doc}\n\n" + (known or f"Known at the **{f.stamp}**.")
    if word in POSITION_VALUES:
        return f"**{word}**: {POSITION_VALUES[word]}. Only in `exit` rules."
    if word in EVENTS:
        return f"**{word}**: {EVENTS[word]}"
    if ds := DATASETS.get(word):
        columns = ", ".join(f"`{c}`" for c in ds.columns)
        return f"**{word}**\n\n{ds.doc}\n\nColumns: {columns}."
    if u := Environment().universes.get(word):
        return f"**{word}**\n\n{u.doc}"
    return KEYWORDS.get(word)


def _about_symbol(doc: Document, s: Symbol) -> str:
    text = f"**{s.kind} {s.name}**"
    if s.detail:
        text += f"\n\n```nick\n{s.detail}\n```"
    if s.kind == "signal" and doc.result is not None:
        owner = _owner(doc, s.span.line)
        for res in doc.result.results:
            if res.strategy is owner and s.name in res.signal_stamps:
                text += f"\n\nKnown at **{_when(res.signal_stamps[s.name])}**."
    return text


def completions(doc: Document, line: int) -> list[Completion]:
    out = [
        Completion(s.name, "name", s.kind, s.detail, s.name)
        for s in _in_scope(doc, line)
        if s.kind != "strategy"
    ]
    for b in BUILTINS.values():
        if b.timing not in _LEAKY:
            args = ", ".join(f"${{{i}:{a}}}" for i, a in enumerate(arg_names(b), 1))
            out.append(Completion(b.name, "function", signature(b), b.doc, f"{b.name}({args})"))
    for f in MARKET_FIELDS.values():
        if not f.stamp.is_never:
            out.append(Completion(f.name, "field", f"known at {f.stamp}", f.doc, f.name))
    for name, doc_ in POSITION_VALUES.items():
        out.append(Completion(name, "field", "only in exit rules", doc_, name))
    for name, u in Environment().universes.items():
        out.append(Completion(name, "field", "built-in universe", u.doc, name))
    for word, text in BLOCKS.items():
        out.append(Completion(word, "block", "", KEYWORDS[word], text))
    taken = {c.label for c in out}
    for word, doc_ in {**KEYWORDS, **EVENTS}.items():
        if word not in taken:
            out.append(Completion(word, "keyword", "", doc_, word))
    return out
