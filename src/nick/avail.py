"""Availability stamps: when a value becomes known (Fonseca 2026, specialised to daily bars)."""

from __future__ import annotations

import enum
from dataclasses import dataclass
from functools import total_ordering


class Phase(enum.IntEnum):
    """Events within one trading day, in the order they happen."""

    PRE_OPEN = 0
    OPEN = 1
    SESSION = 2
    CLOSE = 3
    POST_CLOSE = 4

    @property
    def label(self) -> str:
        return self.name.lower()


class _Kind(enum.IntEnum):
    ALWAYS = 0  # bottom: known before any data exists (constants, parameters)
    AT = 1  # known at a definite event relative to the current bar
    NEVER = 2  # top: depends on data at the end of the sample


@total_ordering
@dataclass(frozen=True, slots=True)
class Avail:
    """An availability stamp. Use the constructors, not the fields."""

    kind: _Kind
    bar: int = 0
    phase: Phase = Phase.PRE_OPEN

    @staticmethod
    def at(bar: int, phase: Phase) -> Avail:
        return Avail(_Kind.AT, bar, phase)

    def _key(self) -> tuple[int, int, int]:
        if self.kind is _Kind.AT:
            return (1, self.bar, int(self.phase))
        return (int(self.kind) * 2, 0, 0)  # ALWAYS -> (0,..), NEVER -> (4,..)

    def __lt__(self, other: object) -> bool:
        if not isinstance(other, Avail):
            return NotImplemented
        return self._key() < other._key()

    def join(self, other: Avail) -> Avail:
        """Least upper bound: the later of the two."""
        return max(self, other)

    def shift(self, bars: int) -> Avail:
        """Move the stamp by `bars` (x[k] is shift(-k))."""
        if self.kind is not _Kind.AT:
            return self
        return Avail(_Kind.AT, self.bar + bars, self.phase)

    @property
    def is_never(self) -> bool:
        return self.kind is _Kind.NEVER

    @property
    def is_always(self) -> bool:
        return self.kind is _Kind.ALWAYS

    def known_strictly_before(self, event: Avail) -> bool:
        """The decision rule: a trade executing at ``event`` may use this value."""
        return self < event

    def __str__(self) -> str:
        if self.kind is _Kind.ALWAYS:
            return "compile time"
        if self.kind is _Kind.NEVER:
            return "the end of the data (never, in real time)"
        if self.bar == 0:
            day = "t"
        elif self.bar > 0:
            day = f"t+{self.bar}"
        else:
            day = f"t{self.bar}"
        return f"{self.phase.label.replace('_', '-')} of {day}"

    def __repr__(self) -> str:
        return f"Avail({self})"


ALWAYS = Avail(_Kind.ALWAYS)
NEVER = Avail(_Kind.NEVER)


def join_all(stamps: list[Avail] | tuple[Avail, ...]) -> Avail:
    out = ALWAYS
    for s in stamps:
        out = out.join(s)
    return out


class ExecEvent(enum.Enum):
    """When a trade decided on bar t is executed."""

    OPEN = ("open", Avail.at(0, Phase.OPEN))
    CLOSE = ("close", Avail.at(0, Phase.CLOSE))
    NEXT_OPEN = ("next_open", Avail.at(1, Phase.OPEN))
    NEXT_CLOSE = ("next_close", Avail.at(1, Phase.CLOSE))

    def __init__(self, keyword: str, stamp: Avail) -> None:
        self.keyword = keyword
        self.stamp = stamp

    @classmethod
    def from_keyword(cls, word: str) -> ExecEvent:
        for e in cls:
            if e.keyword == word:
                return e
        raise KeyError(word)


# names allowed after @ in annotations
ANNOTATION_NAMES: dict[str, Avail] = {
    "const": ALWAYS,
    "pre_open": Avail.at(0, Phase.PRE_OPEN),
    "open": Avail.at(0, Phase.OPEN),
    "session": Avail.at(0, Phase.SESSION),
    "close": Avail.at(0, Phase.CLOSE),
    "post_close": Avail.at(0, Phase.POST_CLOSE),
}
