"""Error codes and rustc-style error rendering."""

from __future__ import annotations

import enum
from dataclasses import dataclass, field

from nick.ast import Span


class Code(enum.Enum):
    E001 = "used before it is known"
    E002 = "reads the future"
    E003 = "full-sample statistic"
    E004 = "centered window"
    E005 = "declared availability is too early"
    E006 = "data is not point-in-time"
    E007 = "event time used as publication time"
    E008 = "universe is not point-in-time (survivorship bias)"
    E009 = "signal depends on itself on the same bar"
    E010 = "back-fill from the future"
    E011 = "resample labels a period before it ends"
    E100 = "unknown name"
    E101 = "wrong number or kind of arguments"
    E102 = "type mismatch"
    E103 = "must be a compile-time constant"
    E104 = "duplicate definition"
    E105 = "missing declaration"
    E106 = "invalid value"
    W001 = "assumption accepted with `allow`"
    W002 = "unused definition"


LOOKAHEAD_CODES = {
    Code.E001,
    Code.E002,
    Code.E003,
    Code.E004,
    Code.E005,
    Code.E006,
    Code.E007,
    Code.E008,
    Code.E009,
    Code.E010,
    Code.E011,
}


class Severity(enum.Enum):
    ERROR = "error"
    WARNING = "warning"


DOCS = "https://samarthpande1510.github.io/NICK/errors/"

_TYPING_PAGES = {
    Code.E100: "e100-unknown-name",
    Code.E101: "e101-wrong-number-of-things-in-the-brackets",
    Code.E102: "e102-the-wrong-kind-of-value",
    Code.E103: "e103-must-be-a-fixed-number",
    Code.E104: "e104-written-twice",
    Code.E105: "e105-something-is-missing",
    Code.E106: "e106-nick-cant-read-this-part",
    Code.W001: "w001-a-problem-you-accepted",
    Code.W002: "w002-never-used",
}


def docs_url(code: Code) -> str:
    page = _TYPING_PAGES.get(code)
    return f"{DOCS}typing/#{page}" if page else f"{DOCS}{code.name.lower()}/"


@dataclass(frozen=True)
class Edit:
    span: Span
    new: str


@dataclass(frozen=True)
class Fix:
    """A change that an editor can make for you."""

    title: str
    edits: tuple[Edit, ...]

    @staticmethod
    def replace(title: str, span: Span, new: str) -> Fix:
        return Fix(title, (Edit(span, new),))

    def apply(self, source: str) -> str:
        starts = [0]
        for line in source.split("\n"):
            starts.append(starts[-1] + len(line) + 1)
        for e in sorted(self.edits, key=lambda e: (e.span.line, e.span.col), reverse=True):
            a = starts[e.span.line - 1] + e.span.col - 1
            z = starts[e.span.end_line - 1] + e.span.end_col - 1
            source = source[:a] + e.new + source[z:]
        return source


@dataclass(frozen=True)
class Diagnostic:
    code: Code
    message: str
    span: Span
    label: str = ""
    notes: tuple[str, ...] = ()
    help: str | None = None
    severity: Severity = Severity.ERROR
    fix: Fix | None = None

    @property
    def is_lookahead(self) -> bool:
        return self.code in LOOKAHEAD_CODES

    def render(self, source: str | None = None, filename: str = "<input>") -> str:
        head = f"{self.severity.value}[NICK-{self.code.name}]: {self.message}"
        lines = [head]
        if self.span.line > 0:
            lines.append(f" --> {filename}:{self.span.line}:{self.span.col}")
            if source is not None:
                src_lines = source.splitlines()
                if 0 < self.span.line <= len(src_lines):
                    text = src_lines[self.span.line - 1]
                    gutter = " " * len(str(self.span.line))
                    end = (
                        self.span.end_col if self.span.end_line == self.span.line else len(text) + 1
                    )
                    width = max(1, end - self.span.col)
                    lines.append(f"{gutter} |")
                    lines.append(f"{self.span.line} | {text}")
                    lines.append(
                        f"{gutter} | {' ' * (self.span.col - 1)}{'^' * width} {self.label}".rstrip()
                    )
        for n in self.notes:
            lines.append(f"  = note: {n}")
        if self.help:
            first, *rest = self.help.splitlines()
            lines.append(f"  = help: {first}")
            lines += [" " * 10 + x for x in rest]
        if fixed := self._fixed_line(source):
            lines.append(f"  = try:  {fixed}")
        return "\n".join(lines)

    def _fixed_line(self, source: str | None) -> str | None:
        """The whole line after the fix, when the fix stays on one line."""
        if source is None or self.fix is None:
            return None
        spans = [e.span for e in self.fix.edits]
        n = spans[0].line
        one_line = all(s.line == s.end_line == n for s in spans)
        if not one_line or any("\n" in e.new for e in self.fix.edits):
            return None
        lines = self.fix.apply(source).splitlines()
        return lines[n - 1].strip() if 0 < n <= len(lines) else None


@dataclass
class DiagnosticBag:
    items: list[Diagnostic] = field(default_factory=list)

    def add(self, d: Diagnostic) -> None:
        key = (d.code, d.span, d.message)
        if any((x.code, x.span, x.message) == key for x in self.items):
            return
        self.items.append(d)

    @property
    def errors(self) -> list[Diagnostic]:
        return [d for d in self.items if d.severity is Severity.ERROR]

    @property
    def warnings(self) -> list[Diagnostic]:
        return [d for d in self.items if d.severity is Severity.WARNING]
