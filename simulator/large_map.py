"""In place of mandeye_gateway.track: a very long invented cave, there at once, that then grows at walking pace.

usage: METRES=2800 PYTHONPATH=gateway python3 simulator/large_map.py [MOST_POINTS]
About 1300 points per metre. Points and way go through the real Tracker, so they are sent, and thinned, like a real map.
app/trial/large.py puts it behind the real live view process.
"""
import os
import sys
import time
import types
from unittest import mock

import numpy as np

sys.modules["rko_lio"] = types.SimpleNamespace(rko_lio_pybind=mock.MagicMock())  # the way is known here, so nothing calculates it
from mandeye_gateway.track import FOLLOWING, MAX_SHOWN, Tracker  # noqa: E402

PER_METRE = 2100  # some fall into the same cell
PACE = 0.7
STEP = 0.5
rng = np.random.default_rng(360)

s = np.arange(0, 60_000, STEP)
heading = 1.1 * np.sin(s / 130) + 0.7 * np.sin(s / 47) + s / 700  # winds, and spreads over more than a kilometre
slope = 0.06 * np.sin(s / 90) - 0.02
middle = np.cumsum(np.stack([np.cos(heading) * np.cos(slope), np.sin(heading) * np.cos(slope), np.sin(slope)], -1) * STEP, axis=0)
middle -= middle[0]


def at(where):
    return np.stack([np.interp(where, s, middle[:, k]) for k in range(3)], -1)


def walls(begin, end):
    n = int((end - begin) * PER_METRE)
    where, a = rng.uniform(begin, end, n), rng.uniform(0, 2 * np.pi, n)
    r = 1.7 + 0.3 * np.sin(1.3 * where) + 0.25 * np.sin(3 * a + where) + 0.1 * np.sin(7 * a - 2.3 * where) + rng.normal(0, 0.01, n)
    turn = np.interp(where, s, heading)
    side = np.stack([-np.sin(turn), np.cos(turn), np.zeros(n)], -1)
    return at(where) + side * (r * np.cos(a))[:, None] + np.array([0, 0, 1]) * (r * np.sin(a))[:, None]


def main():
    out = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)
    tracker = Tracker(out.write, int(sys.argv[1]) if len(sys.argv) > 1 else MAX_SHOWN)

    def go(begin, end):
        turn = np.interp(end, s, heading)
        tracker.pose[:3, :3] = [[np.cos(turn), -np.sin(turn), 0], [np.sin(turn), np.cos(turn), 0], [0, 0, 1]]
        tracker.pose[:3, 3] = at(end)
        tracker.walked = end
        tracker.show(walls(begin, end))
        tracker.tell(int(end / PACE * 1e9), FOLLOWING)

    metres = float(os.environ.get("METRES", 2800))
    for begin in np.arange(0, metres, 2.0):
        go(begin, begin + 2)
    out.flush()
    print("points:", tracker.shown[:256 >> tracker.step].sum(), "step:", tracker.step, file=sys.stderr, flush=True)
    while os.getppid() != 1:
        time.sleep(0.1)
        go(metres, metres + 0.1 * PACE)
        metres += 0.1 * PACE
        out.flush()


if __name__ == "__main__":
    try:
        main()
    except (BrokenPipeError, KeyboardInterrupt):
        pass
