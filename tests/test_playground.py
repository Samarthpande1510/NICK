"""The page where you try NICK in a browser."""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from nick.data.nifty import SAMPLE, load, to_panel

HERE = Path(__file__).parents[1] / "website/src/playground"
LESSON = HERE.parent / "content/docs/start/backtest.mdx"
EXAMPLES = {p.stem: p.read_text(encoding="utf-8") for p in (HERE / "examples").glob("*.nick")}

spec = importlib.util.spec_from_file_location("playground", HERE / "playground.py")
pg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pg)


@pytest.fixture(scope="module")
def panel():
    return pg.load_panel(HERE / "sample.npz")


def run(src, panel, period="2023"):
    return json.loads(pg.run(src, panel, period))


def test_it_has_the_same_prices_as_nk_run(panel):
    real = to_panel(load(SAMPLE))
    assert (panel.dates, panel.symbols) == (real.dates, real.symbols), "run website/generate.py"
    assert panel.actions == real.actions and not real.endings
    assert (panel.member == real.member).all()
    for f, x in real.fields.items():
        assert np.array_equal(panel.fields[f], x, equal_nan=True), f


def test_lesson_6_gives_the_same_numbers(panel):
    [s] = run(EXAMPLES["trend"], panel)["strategies"]
    assert round(s["final"]) == 1_121_771
    assert f"about {s['hold'][-1] - 1:.1%} over the same year" in LESSON.read_text(encoding="utf-8")
    assert len(s["dates"]) == len(s["equity"]) == len(s["hold"]) == 246


@pytest.mark.parametrize("period", ["2023", "2024", "both"])
@pytest.mark.parametrize("name", sorted(set(EXAMPLES) - {"cheat"}))
def test_examples_run(name, period, panel):
    out = run(EXAMPLES[name], panel, period)
    assert out["ok"] and not out["problems"]
    assert len(out["strategies"][0]["trades"]) > 5


def test_the_cheating_one_is_stopped(panel):
    out = run(EXAMPLES["cheat"], panel)
    assert [p["code"] for p in out["problems"]] == ["E001"] and not out["strategies"]


def test_other_problems_are_explained(panel):
    trend = EXAMPLES["trend"]
    assert json.loads(pg.check("strategy"))[0]["severity"] == "error"
    mine = trend.replace("{ NIFTY50_PIT }", "{ prices(price.csv), members(member.csv) }")
    assert "CSV" in run(mine, panel)["strategies"][0]["problem"]
    clash = trend.replace("exit when crosses_below(fast, slow)", "exit when close > 0")
    assert "on_conflict" in run(clash, panel)["strategies"][0]["problem"]


def test_it_needs_nothing_a_browser_lacks():
    code = (
        f"import sys; sys.path.insert(0, {str(HERE)!r}); import playground;"
        "print([m for m in ('polars', 'pandas', 'pyarrow') if m in sys.modules])"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "[]"
