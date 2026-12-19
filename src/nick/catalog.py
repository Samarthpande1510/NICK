"""What the checker knows about the data a strategy may read.

Availability types are only as good as the stamps on the leaves. This module is
the single place where leaf stamps are defined: market fields, outside datasets
and universes. Each entry states the assumption it rests on, so that the
guarantee NICK gives can be stated precisely ("no look-ahead, *given* that the
data's timestamps are correct").
"""

from __future__ import annotations

import enum
from dataclasses import dataclass, field

from nick.avail import NEVER, Avail, Phase


@dataclass(frozen=True, slots=True)
class MarketField:
    name: str
    stamp: Avail
    doc: str
    # Why a NEVER-stamped field is unusable, shown in the error.
    leak_reason: str | None = None
    fix: str | None = None


_AT_OPEN = Avail.at(0, Phase.OPEN)
_AT_CLOSE = Avail.at(0, Phase.CLOSE)

MARKET_FIELDS: dict[str, MarketField] = {
    f.name: f
    for f in [
        MarketField(
            "open", _AT_OPEN, "Official opening price of bar t (set by the opening auction)."
        ),
        MarketField("high", _AT_CLOSE, "Highest traded price of bar t. Final only at the close."),
        MarketField("low", _AT_CLOSE, "Lowest traded price of bar t. Final only at the close."),
        MarketField("close", _AT_CLOSE, "Official closing price of bar t (unadjusted)."),
        MarketField("volume", _AT_CLOSE, "Shares traded during bar t."),
        MarketField("vwap", _AT_CLOSE, "Volume-weighted average price of bar t."),
        MarketField(
            "adj_close",
            NEVER,
            "Back-adjusted close: past prices rescaled for every later split and dividend.",
            leak_reason=(
                "back-adjusted prices are rewritten after every later split and dividend, so the "
                "value for bar t depends on corporate actions after t (Tu, Xiang and Huang, 2026)"
            ),
            fix="use `close`; NICK adjusts windows point-in-time, using only actions known at t",
        ),
    ]
}


class Role(enum.Enum):
    VALUE = "value"
    EVENT_TIME = "event time"  # what period the row describes (e.g. fiscal quarter end)
    PUBLICATION_TIME = "publication time"  # when the row became public


@dataclass(frozen=True, slots=True)
class Dataset:
    name: str
    columns: dict[str, Role]
    point_in_time: bool
    doc: str


DATASETS: dict[str, Dataset] = {
    d.name: d
    for d in [
        Dataset(
            "fundamentals",
            {
                "period_end": Role.EVENT_TIME,
                "report_date": Role.PUBLICATION_TIME,
                "eps": Role.VALUE,
                "revenue": Role.VALUE,
                "book_value": Role.VALUE,
                "net_income": Role.VALUE,
            },
            point_in_time=True,
            doc="Quarterly results as first reported, one row per filing (restatements are new rows).",
        ),
        Dataset(
            "fundamentals_latest",
            {
                "period_end": Role.EVENT_TIME,
                "report_date": Role.PUBLICATION_TIME,
                "eps": Role.VALUE,
                "revenue": Role.VALUE,
                "book_value": Role.VALUE,
                "net_income": Role.VALUE,
            },
            point_in_time=False,
            doc="Quarterly results as they stand today, after all restatements.",
        ),
        Dataset(
            "esg",
            {
                "period_end": Role.EVENT_TIME,
                "publish_date": Role.PUBLICATION_TIME,
                "score": Role.VALUE,
                "e_score": Role.VALUE,
                "s_score": Role.VALUE,
                "g_score": Role.VALUE,
            },
            point_in_time=True,
            doc="ESG scores with the date each score was published.",
        ),
    ]
}

# A dataset row published on calendar day d may arrive after the close of d, so
# the conservative stamp of a row is post-close of its publication bar.
PUBLICATION_PHASE = Phase.POST_CLOSE


@dataclass(frozen=True, slots=True)
class UniverseInfo:
    name: str
    point_in_time: bool
    doc: str


# Membership of a point-in-time universe on bar t is announced in advance, so it
# is known before the open of t.
MEMBERSHIP_STAMP = Avail.at(0, Phase.PRE_OPEN)


@dataclass(frozen=True)
class Environment:
    """Everything outside the strategy that the checker needs. Tests swap it."""

    fields: dict[str, MarketField] = field(default_factory=lambda: dict(MARKET_FIELDS))
    datasets: dict[str, Dataset] = field(default_factory=lambda: dict(DATASETS))
    universes: dict[str, UniverseInfo] = field(
        default_factory=lambda: {
            "NIFTY50": UniverseInfo(
                "NIFTY50",
                point_in_time=False,
                doc="Current NIFTY 50 constituents (historical membership not loaded yet).",
            ),
            "NIFTY50_PIT": UniverseInfo(
                "NIFTY50_PIT",
                point_in_time=True,
                doc="NIFTY 50 with historical membership, as of each bar.",
            ),
        }
    )
