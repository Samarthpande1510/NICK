"""The made-up prices that come with NICK."""

import re
from datetime import date
from pathlib import Path

import numpy as np
import polars as pl
import pytest

from nick.data.nifty import SAMPLE, load, read_events, read_membership, to_panel, validate
from nick.engine import Backtest
from nick.parser import parse

DOCS = Path(__file__).parents[1] / "website/src/content/docs"


@pytest.fixture(scope="module")
def sample():
    return load(SAMPLE)


def test_it_is_small():
    assert sum(f.stat().st_size for f in SAMPLE.iterdir()) < 500_000


def test_it_says_it_is_made_up(sample):
    assert sample.meta["sample"] and "made up" in sample.meta["source"]
    names = set(sample.prices["symbol"])
    assert not names & (set(read_events()["symbol"]) | set(read_membership()["symbol"]))


def test_prices_make_sense(sample):
    p = sample.prices
    assert validate(p, sample.actions) == []
    assert p.null_count().sum_horizontal().item() == 0
    assert (p["low"] > 0).all() and (p["volume"] > 0).all()
    top, bottom = pl.max_horizontal("open", "close"), pl.min_horizontal("open", "close")
    assert p.filter((pl.col("high") < top) | (pl.col("low") > bottom)).is_empty()
    assert (p["date"].min(), p["date"].max()) == (date(2023, 1, 2), date(2024, 12, 31))


def test_it_has_splits_dividends_and_index_changes(sample):
    assert set(sample.actions["kind"]) == {"split", "dividend"}
    panel = to_panel(sample)
    assert (panel.member.sum(axis=1) == 50).all()
    assert len(sample.membership) > 50


def test_it_moves_like_the_real_market(sample):
    # the NIFTY 50 in 2023 and 2024: 0.23, 0.12, 0.21, 0.41, 7
    panel = to_panel(sample)
    close, open_ = np.log(panel.fields["close"]), np.log(panel.fields["open"])
    r, night = np.diff(close, axis=0), open_[1:] - close[:-1]
    for a in panel.actions:
        r[a.ex_bar - 1, a.symbol] += np.log(a.ratio)
        night[a.ex_bar - 1, a.symbol] += np.log(a.ratio)
    market = r.mean(axis=1)
    alike = np.corrcoef(r.T)[np.triu_indices(r.shape[1], 1)]
    kurtosis = ((r - r.mean(0)) ** 4).mean(0) / r.var(0) ** 2
    assert 0.20 < np.median(r.std(axis=0)) * 252**0.5 < 0.28
    assert 0.10 < market.std() * 252**0.5 < 0.15
    assert 0.15 < np.median(alike) < 0.30
    assert 0.35 < np.median(night.std(axis=0) / r.std(axis=0)) < 0.50
    assert 5 < np.median(kurtosis) < 9


def blocks():
    pages = [DOCS / "start/first-strategy.mdx", DOCS / "reference/recipes.md"]
    for page in pages:
        for text in re.findall(r"```nick[^\n]*\n(.*?)```", page.read_text(), re.DOTALL):
            if "universe" in text and "strategy" in text:
                yield from parse(text).strategies


def test_the_strategies_in_the_docs_run_on_it(sample):
    panel = to_panel(sample)
    ran = 0
    for s in blocks():
        r = Backtest(s, panel).run()
        assert len(r.trades) > 20 and np.isfinite(r.equity).all(), s.name
        ran += 1
    assert ran >= 6
