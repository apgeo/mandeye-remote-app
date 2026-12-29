"""Compares two calculated ways of the same walk. Prints only numbers: no coordinates, no pictures.

usage: compare_ways.py OURS REFERENCE [--align S] [--every M] [--shift S] [--warnings EVENTS.csv] [--bad SHARE]

OURS       from "mandeye-odometry play --way", REFERENCE from it with other settings, or from HDMapping's step 1 (scripts/lio_to_tum.py
           there). Both have lines  t x y z qx qy qz qw. --shift is added to the times of OURS.
--align    only the first S seconds of the walk (default 10) make the two maps one. What follows is the error that has gathered.
           From pose to pose, so that it also works while standing.
--every    error of pieces: after every M metres walked (default 10) the start of the piece is aligned again.
--warnings from "play --events": which warnings came where the pieces differ by more than --bad (default 0.05, share of M).

This is a comparison with another calculation, not with the truth.
"""
import argparse

import numpy as np
from scipy.spatial.transform import Rotation, Slerp


def read(name, shift=0.0):
    a = np.loadtxt(name, ndmin=2)
    a[:, 0] += shift
    _, first = np.unique(a[:, 0], return_index=True)
    return a[first]


def at(way, t):
    p = np.stack([np.interp(t, way[:, 0], way[:, i]) for i in (1, 2, 3)], -1)
    return p, Slerp(way[:, 0], Rotation.from_quat(way[:, 4:8]))(t)


def together(a, b, hole=1.0):
    """The same moments of both, ten a second, where both have a pose near by."""
    t = np.arange(max(a[0, 0], b[0, 0]) + 0.05, min(a[-1, 0], b[-1, 0]) - 0.05, 0.1)
    for w in (a, b):
        i = np.searchsorted(w[:, 0], t)
        t = t[w[np.minimum(i, len(w) - 1), 0] - w[np.maximum(i - 1, 0), 0] < hole]
    return t


def walked(p):
    """Metres along the way without the swaying of the hand."""
    k = np.ones(10) / 10
    smooth = np.stack([np.convolve(np.pad(c, (5, 4), "edge"), k, "valid") for c in p.T], -1)
    return np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(smooth, axis=0), axis=1))])


def pieces(pa, ra, pb, rb, way, every):
    """For every start: how far the ends are apart after M metres, seen from the start."""
    j = np.searchsorted(way, way + every)
    i = np.flatnonzero(j < len(way))
    j = j[i]
    a, b = ra[i].inv().apply(pa[j] - pa[i]), rb[i].inv().apply(pb[j] - pb[i])
    turn = np.degrees(((ra[i].inv() * ra[j]).inv() * (rb[i].inv() * rb[j])).magnitude())
    return i, j, np.linalg.norm(a - b, axis=1), turn


def compare(ours, reference, align=10.0, every=10.0):
    t = together(ours, reference)
    (pa, ra), (pb, rb) = at(ours, t), at(reference, t)
    n = max(1, int(np.searchsorted(t, t[0] + align)))
    turn = (rb[:n] * ra[:n].inv()).mean()
    shift = (pb[:n] - turn.apply(pa[:n])).mean(0)
    off = np.linalg.norm(turn.apply(pa) + shift - pb, axis=1)
    way = walked(pb)
    i, j, apart, turned = pieces(pa, ra, pb, rb, way, every)
    return dict(t=t, off=off, way=way, i=i, j=j, apart=apart, turned=turned)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("ours")
    p.add_argument("reference")
    p.add_argument("--align", type=float, default=10)
    p.add_argument("--every", type=float, default=10)
    p.add_argument("--shift", type=float, default=0)
    p.add_argument("--warnings")
    p.add_argument("--bad", type=float, default=0.05)
    a = p.parse_args()
    ours, reference = read(a.ours, a.shift), read(a.reference)
    c = compare(ours, reference, a.align, a.every)
    print(f"{c['t'][-1] - c['t'][0]:.0f} s, {c['way'][-1]:.0f} m walked")
    print(f"start aligned: apart at the end {c['off'][-1]:.2f} m, median {np.median(c['off']):.2f}, at most {c['off'].max():.2f}")
    if len(c["apart"]):
        q = np.percentile(c["apart"], [50, 90, 100]) * 100
        print(f"every {a.every:g} m: median {q[0]:.1f} cm, 90% {q[1]:.1f}, at most {q[2]:.1f}; turned {np.median(c['turned']):.2f} degrees, at most {c['turned'].max():.2f}")
    if a.warnings and len(c["apart"]):
        t = c["t"]
        bad = np.zeros(len(t), bool)
        for i, j in zip(c["i"], c["j"]):
            if (c["apart"][(c["i"] == i)] > a.bad * a.every).any():
                bad[i:j + 1] = True
        opened, spans = {}, []
        for line in open(a.warnings):
            when, kind, phase, _ = line.split(",")
            when = float(when) + a.shift
            if phase == "begin":
                opened[kind] = when
            elif phase == "end" and kind in opened:
                spans.append((kind, opened.pop(kind), when))
        spans += [(kind, when, t[-1]) for kind, when in opened.items()]
        print(f"in {bad.mean() * 100:.1f} % of the time the pieces differ by more than {a.bad * 100:g} %")
        for kind in sorted({s[0] for s in spans}):
            mine = [s for s in spans if s[0] == kind]
            right = sum(bad[(t >= b - 1) & (t <= e)].any() for _, b, e in mine)
            print(f"  {kind}: {len(mine)} warnings, {sum(e - b for _, b, e in mine):.0f} s, {right} of them where the pieces differ")
