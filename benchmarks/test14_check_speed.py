"""Test 14: seconds to check a strategy in NICK, weir and sigc.

Run: taskset -c 0 python benchmarks/test14_check_speed.py benchmarks/results
Needs all three in one environment, see test 6. It runs other people's code, so do it walled off.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pysigc
from outside.rivals import sigc
from test8_weir import chain, check, parse_one, save, timed, weir_run


def sigc_chain(n: int, lag: int = 1) -> str:
    lines = ["s0 = close"]
    lines += [f"s{i} = rolling_mean(s{i - 1}, 3) + lag(s{i // 2}, 1)" for i in range(1, n - 1)]
    lines.append(f"s{n - 1} = rolling_mean(s{n - 2}, 3) + lag(s{(n - 1) // 2}, {lag})")
    return sigc(f"s{n - 1} - close", setup="\n".join(lines))


def main(out: Path) -> None:
    rows, space = [], weir_run("")
    for n in (10, 100, 1000):
        a, b = chain(n)
        c = sigc_chain(n)
        assert check(parse_one(a)).ok
        try:
            pysigc.compile(sigc_chain(n, -1))
        except RuntimeError as e:
            print("sigc refuses the look ahead:", str(e).splitlines()[0][:120])
        else:
            raise AssertionError("sigc accepted a look ahead")
        code = compile(b, "strategy", "exec")
        rows.append((
            n,
            timed(lambda a=a: check(parse_one(a))),
            timed(lambda c=code: exec(c, dict(space)), 7 if n < 1000 else 3),  # noqa: S102
            timed(lambda c=c: pysigc.compile(c)),
        ))  # fmt: skip
        print(*rows[-1], sep=" | ", flush=True)
    save(
        [(n, *(f"{x:.6f}" for x in r)) for n, *r in rows],
        ("signals", "nick_seconds", "weir_seconds", "sigc_seconds"),
        out / "test14_check_speed.csv",
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]))
