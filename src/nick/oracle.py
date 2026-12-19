"""The dynamic leak oracle: an independent check of the static checker.

Fonseca (2026, sec. 8.2) defines look-ahead freedom as non-interference: the
decision taken for bar t must not change when any datum that is not yet known
when the trade executes is changed. The oracle tests exactly that definition:

1. evaluate the strategy on the data with the slow reference evaluator;
2. replace every datum whose knowledge time is at or after the execution event
   of bar t with random values (prices, volumes, index membership, published
   rows of outside datasets, corporate actions), and add a few new future rows;
3. evaluate again and compare the decisions for bar t.

A difference is a *witnessed* leak. No difference proves nothing on its own, so
the property tests run the oracle on many random strategies, bars and
perturbations: if the checker accepts a strategy and the oracle ever finds a
difference, the checker is unsound and the test fails.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from nick import ast as A
from nick.avail import ExecEvent, Phase
from nick.catalog import Environment
from nick.evaluator import Evaluator
from nick.panel import FIELD_PHASE, Action, Filing, Panel


@dataclass(frozen=True)
class Witness:
    bar: int
    rule_index: int  # -1 for the position size
    event: ExecEvent
    before: np.ndarray
    after: np.ndarray

    def __str__(self) -> str:
        what = "position size" if self.rule_index < 0 else f"rule {self.rule_index}"
        return f"{what} at bar {self.bar} (executes at {self.event.keyword}) changed: {self.before} -> {self.after}"


def _cutoff(t: int, event: ExecEvent) -> tuple[int, int]:
    s = event.stamp
    return (t + s.bar, int(s.phase))


def _not_known(bar: int, phase: Phase, cut: tuple[int, int]) -> bool:
    """True if a datum known at (bar, phase) is NOT known strictly before the cutoff."""
    return (bar, int(phase)) >= cut


def perturb(panel: Panel, t: int, event: ExecEvent, rng: np.random.Generator) -> Panel:
    """A copy of ``panel`` with everything not yet known at ``event`` of bar t randomised."""
    cut = _cutoff(t, event)
    p = panel.copy()
    T, S = p.T, p.S
    for name, arr in p.fields.items():
        ph = FIELD_PHASE[name]
        for u in range(T):
            if _not_known(u, ph, cut):
                scale = 1e5 if name == "volume" else 100.0
                arr[u] = scale * np.exp(rng.normal(0, 0.5, size=S))
    for u in range(T):
        if _not_known(u, Phase.PRE_OPEN, cut):
            p.member[u] = rng.random(S) > 0.5
    for src, rows in p.filings.items():
        new: list[Filing] = []
        for r in rows:
            if _not_known(r.pub_bar, Phase.POST_CLOSE, cut):
                new.append(
                    Filing(
                        r.symbol, r.period, r.pub_bar, {k: float(rng.normal(0, 10)) for k in r.values}, r.period_end_bar
                    )
                )
            else:
                new.append(r)
        # Future restatements of periods that were already published.
        if rows:
            for _ in range(3):
                r = rows[int(rng.integers(0, len(rows)))]
                pub = int(rng.integers(max(cut[0], 0), T)) if cut[0] < T else T
                if pub < T:
                    new.append(
                        Filing(
                            r.symbol, r.period, pub, {k: float(rng.normal(0, 10)) for k in r.values}, r.period_end_bar
                        )
                    )
        p.filings[src] = new
    acts = [a for a in p.actions if not _not_known(a.ex_bar, Phase.PRE_OPEN, cut)]
    for _ in range(int(rng.integers(0, 3))):
        lo = max(cut[0], 1)
        if lo < T:
            acts.append(Action(int(rng.integers(0, S)), int(rng.integers(lo, T)), float(rng.choice([2.0, 3.0, 0.5]))))
    p.actions = acts
    return p


def _same(a: np.ndarray, b: np.ndarray) -> bool:
    if a.shape != b.shape:
        return False
    both_nan = np.isnan(a) & np.isnan(b)
    with np.errstate(invalid="ignore"):
        eq = (a == b) | both_nan
    return bool(eq.all())


def find_leak(
    strategy: A.Strategy,
    panel: Panel,
    rng: np.random.Generator,
    *,
    bars: list[int] | None = None,
    perturbations: int = 3,
    env: Environment | None = None,
) -> Witness | None:
    """Search for a witnessed leak. Returns the first one found, or None."""
    env = env or Environment()
    rules = strategy.of_type(A.Rule)
    base = Evaluator(strategy, panel, env)
    if bars is None:
        bars = sorted({int(x) for x in rng.integers(0, panel.T, size=6)})
    events = sorted({r.event for r in rules}, key=lambda e: e.stamp)
    entries = sorted({r.event for r in rules if r.action.startswith("enter")}, key=lambda e: e.stamp)
    entry_ev = entries[0] if entries else None
    for t in bars:
        dec0, size0 = base.decisions_at(t)
        for ev in events:
            for _ in range(perturbations):
                p2 = perturb(panel, t, ev, rng)
                dec1, size1 = Evaluator(strategy, p2, env).decisions_at(t)
                for i, r in enumerate(rules):
                    if r.event is ev and not _same(dec0[i], dec1[i]):
                        return Witness(t, i, ev, dec0[i], dec1[i])
                # inverse_vol sizes positions when the earliest entry executes
                if ev is entry_ev and size0 is not None and size1 is not None and not _same(size0, size1):
                    return Witness(t, -1, ev, size0, size1)
    return None


__all__ = ["Witness", "find_leak", "perturb"]
