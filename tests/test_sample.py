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
    assert sum(f.stat().st_size for f in SAMPLE.iterdir()) < 1_000_000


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
    assert (p["date"].min(), p["date"].max()) == (date(2015, 1, 1), date(2024, 12, 31))


def test_it_has_splits_dividends_and_index_changes(sample):
    assert set(sample.actions["kind"]) == {"split", "dividend"}
    panel = to_panel(sample)
    assert (panel.member.sum(axis=1) == 30).all()
    assert len(sample.membership) > 30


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
