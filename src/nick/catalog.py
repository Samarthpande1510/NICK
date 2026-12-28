"""Leaf stamps for market fields, datasets and universes."""

from __future__ import annotations

import enum
from dataclasses import dataclass, field

from nick import ast as A
from nick.avail import NEVER, Avail, Phase


@dataclass(frozen=True, slots=True)
class MarketField:
    name: str
    stamp: Avail
    doc: str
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
    EVENT_TIME = "event time"
    PUBLICATION_TIME = "publication time"


@dataclass(frozen=True, slots=True)
class Dataset:
    name: str
    columns: dict[str, Role]
    point_in_time: bool
    doc: str
    event: str = "when the period ends"
    why_late: str = (
        "results for a quarter are published weeks after the quarter ends; "
        "using the period end makes them visible too early"
    )


_ECONOMY = {
    "period_end": Role.EVENT_TIME,
    "release_date": Role.PUBLICATION_TIME,
    "inflation": Role.VALUE,
    "gdp_growth": Role.VALUE,
    "unemployment": Role.VALUE,
    "industrial_production": Role.VALUE,
}
_ECONOMY_LATE = (
    "figures for a month come out weeks after it ends; "
    "using the period end makes them visible too early"
)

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
        Dataset(
            "economy",
            dict(_ECONOMY),
            point_in_time=True,
            doc="Figures about the whole country as first released; a revision is a new row.",
            why_late=_ECONOMY_LATE,
        ),
        Dataset(
            "economy_latest",
            dict(_ECONOMY),
            point_in_time=False,
            doc="Figures about the whole country as they stand today, after all revisions.",
            why_late=_ECONOMY_LATE,
        ),
        Dataset(
            "insider_trades",
            {
                "trade_date": Role.EVENT_TIME,
                "disclosure_date": Role.PUBLICATION_TIME,
                "shares": Role.VALUE,
                "value": Role.VALUE,
            },
            point_in_time=True,
            doc="Dealings by a company's own directors and staff, below zero for a sale, "
            "with the date each one was made public.",
            event="when the deal was made",
            why_late=(
                "insiders tell the exchange about a deal days after they make it; "
                "using the trade date makes it visible too early"
            ),
        ),
    ]
}

PUBLICATION_PHASE = Phase.POST_CLOSE


@dataclass(frozen=True, slots=True)
class UniverseInfo:
    name: str
    point_in_time: bool
    doc: str


MEMBERSHIP_STAMP = Avail.at(0, Phase.PRE_OPEN)


@dataclass(frozen=True)
class Environment:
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

    def info(self, u: A.Universe) -> UniverseInfo | None:
        if u.files:
            return UniverseInfo(u.name, u.file("members") is not None, "Your own files.")
        return self.universes.get(u.name)
