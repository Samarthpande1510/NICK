"""Compiler diagnostics: error codes, messages and source rendering.

The format follows rustc's: a code, a one-line summary, the source line with a
caret under the offending expression, then notes and a suggested fix.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass, field

from nick.ast import Span


class Code(enum.Enum):
    # Look-ahead errors (the point of NICK).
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
    # Ordinary static errors.
    E100 = "unknown name"
    E101 = "wrong number or kind of arguments"
    E102 = "type mismatch"
    E103 = "must be a compile-time constant"
    E104 = "duplicate definition"
    E105 = "missing declaration"
    E106 = "invalid value"
    # Warnings.
    W001 = "assumption accepted with `allow`"
    W002 = "unused signal"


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


@dataclass(frozen=True)
class Diagnostic:
    code: Code
    message: str
    span: Span
    label: str = ""
    notes: tuple[str, ...] = ()
    help: str | None = None
    severity: Severity = Severity.ERROR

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
            lines.append(f"  = help: {self.help}")
        return "\n".join(lines)


@dataclass
class DiagnosticBag:
    items: list[Diagnostic] = field(default_factory=list)

    def add(self, d: Diagnostic) -> None:
        # The same root cause reached through several paths is reported once.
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
