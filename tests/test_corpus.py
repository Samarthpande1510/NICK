"""Corpus verdicts, cross-checked with the oracle."""

import re
from pathlib import Path

import numpy as np
import pytest

from nick.checker import check_program
from nick.diagnostics import Code
from nick.oracle import find_leak
from nick.panel import random_panel
from nick.parser import parse, parse_one

ROOT = Path(__file__).resolve().parent.parent / "corpus"
FILES = sorted(ROOT.glob("*/*.nick"))

NOT_WITNESSABLE = {"E005"}


def expected(path: Path) -> str:
    m = re.search(r"# expect: (\S+)", path.read_text())
    assert m, f"{path.name} has no '# expect:' line"
    return m.group(1)


def test_corpus_size():
    assert len(list(ROOT.glob("leaky/*.nick"))) >= 30
    assert len(list(ROOT.glob("clean/*.nick"))) >= 20


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.stem)
def test_checker_verdict(path: Path):
    r = check_program(parse(path.read_text()))
    exp = expected(path)
    if exp == "ok":
        assert r.ok, r.render(path.read_text(), path.name)
    else:
        codes = {d.code.name for d in r.errors}
        assert codes == {exp}, r.render(path.read_text(), path.name)
        assert all(d.code is Code[exp] for d in r.errors)


@pytest.fixture(scope="module")
def panel():
    p = random_panel(np.random.default_rng(20261219), T=80, S=4)
    p.symbols = ["HDFCBANK", "ITC", "TCS", "WIPRO"]
    return p


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.stem)
def test_oracle_agrees(path: Path, panel):
    exp = expected(path)
    text = path.read_text()
    if re.search(r"\b(entry_price|bars_held|pnl)\b", text):
        pytest.skip("position values need the backtest engine; test_engine covers this file")
    s = parse_one(text)
    rng = np.random.default_rng(7)
    if exp == "ok":
        assert find_leak(s, panel, rng, bars=list(range(panel.T)), perturbations=2) is None
    elif exp == "E009":
        pytest.skip("circular definitions have no meaning to evaluate")
    elif exp not in NOT_WITNESSABLE:
        w = None
        for seed in range(3):
            w = find_leak(
                s, panel, np.random.default_rng(seed), bars=list(range(panel.T)), perturbations=3
            )
            if w:
                break
        assert w is not None, f"oracle found no leak in {path.name}"
