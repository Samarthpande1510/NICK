"""Draws docs/assets/leak-*.svg: the same rule on random prices, with and without look-ahead."""

from pathlib import Path

import numpy as np

STOCKS, DAYS, VOL, WINDOW, SEED = 50, 750, 0.015, 20, 1
OUT = Path(__file__).parent.parent / "docs" / "assets"
W, H = 880, 420
LEFT, RIGHT, TOP, BOTTOM = 56, 190, 92, 48
LIGHT = {"bg": "#ffffff", "ink": "#191919", "soft": "#666666", "grid": "#e6e6e6"}
DARK = {"bg": "#191919", "ink": "#efefef", "soft": "#9c9c9c", "grid": "#333333"}
LIGHT |= {"leak": "#f47230", "fair": "#257de0"}
DARK |= {"leak": "#e76624", "fair": "#338ced"}


def curves(seed: int = SEED) -> tuple[np.ndarray, np.ndarray]:
    noise = np.random.default_rng(seed).normal(0, VOL, (DAYS, STOCKS))
    returns = np.exp(noise - VOL**2 / 2) - 1
    close = 100 * np.cumprod(1 + returns, axis=0)
    total = np.cumsum(np.vstack([np.zeros(STOCKS), close]), axis=0)
    sma = np.full_like(close, np.nan)
    sma[WINDOW - 1 :] = (total[WINDOW:] - total[:-WINDOW]) / WINDOW
    signal = (close > sma).astype(float)
    shifted = np.vstack([np.zeros(STOCKS), signal[:-1]])
    leaky = 100 * np.cumprod(1 + (signal * returns).mean(axis=1))
    fair = 100 * np.cumprod(1 + (shifted * returns).mean(axis=1))
    return np.insert(leaky, 0, 100), np.insert(fair, 0, 100)


def draw(leaky: np.ndarray, fair: np.ndarray, c: dict[str, str]) -> str:
    top = 100 * np.ceil(leaky.max() / 100)

    def x(i: float) -> float:
        return LEFT + i / DAYS * (W - LEFT - RIGHT)

    def y(v: float) -> float:
        return H - BOTTOM - v / top * (H - TOP - BOTTOM)

    def text(px: float, py: float, s: str, size: int, ink: str, more: str = "") -> str:
        return (
            f'<text x="{px:.0f}" y="{py:.0f}" font-size="{size}" fill="{c[ink]}" {more}>{s}</text>'
        )

    out = [
        (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" role="img" '
            'font-family="-apple-system,Segoe UI,Inter,Helvetica,Arial,sans-serif">'
        ),
        f'<rect width="{W}" height="{H}" rx="10" fill="{c["bg"]}"/>',
        text(24, 36, "Random prices. Nothing can predict them.", 20, "ink", 'font-weight="600"'),
        text(
            24, 60, "What ₹100 becomes with “buy when the close is above its average”", 14, "soft"
        ),
    ]
    for v in range(0, int(top) + 1, 100):
        out.append(
            f'<path d="M{LEFT} {y(v):.1f}H{W - RIGHT}" stroke="{c["grid"]}" stroke-width="1"/>'
        )
        out.append(text(LEFT - 8, y(v) + 4, f"₹{v}", 12, "soft", 'text-anchor="end"'))
    for year in range(4):
        label = f"Year {year}" if year else "Start"
        out.append(text(x(250 * year), H - 22, label, 12, "soft", 'text-anchor="middle"'))
    for data, ink, name in ((leaky, "leak", "One missing .shift(1)"), (fair, "fair", "Fixed")):
        points = " ".join(f"{x(i):.1f},{y(v):.1f}" for i, v in enumerate(data))
        end = y(data[-1])
        out.append(
            f'<polyline points="{points}" fill="none" stroke="{c[ink]}" stroke-width="2" '
            'stroke-linejoin="round" stroke-linecap="round"/>'
        )
        out.append(
            f'<circle cx="{x(DAYS):.1f}" cy="{end:.1f}" r="5" fill="{c[ink]}" '
            f'stroke="{c["bg"]}" stroke-width="2"/>'
        )
        out.append(text(x(DAYS) + 12, end - 2, f"₹{data[-1]:.0f}", 20, "ink", 'font-weight="600"'))
        out.append(text(x(DAYS) + 12, end + 16, name, 13, "soft"))
    return "\n".join([*out, "</svg>"]) + "\n"


if __name__ == "__main__":
    lines = curves()
    for name, colours in (("light", LIGHT), ("dark", DARK)):
        (OUT / f"leak-{name}.svg").write_text(draw(*lines, colours), encoding="utf-8")
    print(f"with look-ahead {lines[0][-1]:.0f}, without {lines[1][-1]:.0f}")
