# -*- coding: utf-8 -*-
"""moves.jsonl から、アームごとの AI のリードの推移と「勝負が決まる手数」を出す（KataGo 不要・出力は ASCII）。

    python docs/superpowers/specs/calibration-data/enigma-fill/lead_trajectory.py experiments/selfplay/<dir>
"""
import collections
import json
import statistics as st
import sys

run = sys.argv[1].rstrip("/\\") + "/"
by = collections.defaultdict(list)
for line in open(run + "moves.jsonl", encoding="utf-8"):
    r = json.loads(line)
    by[(r["arm"], r["seed"])].append(r)

arms = sorted({a for a, _ in by})
print("arm : median AI lead at move 40 / 60 / 80 / 100 / 120 | first move with lead >= 15 (median, n never) | >= 30")
for a in arms:
    games = [sorted(v, key=lambda r: r["depth"]) for (aa, _), v in by.items() if aa == a]
    cols = []
    for d in (40, 60, 80, 100, 120):
        vals = [next((r["lead_after_ai"] for r in g if r["depth"] >= d and r.get("lead_after_ai") is not None), None) for g in games]
        vals = [v for v in vals if v is not None]
        cols.append("%+6.1f" % st.median(vals))
    out = []
    for th in (15, 30):
        firsts = [next((r["depth"] for r in g if (r.get("lead_after_ai") or -99) >= th), None) for g in games]
        got = [f for f in firsts if f is not None]
        out.append("%5.0f (never %d)" % (st.median(got), len(firsts) - len(got)))
    print("%-3s : %s | %s | %s" % (a, " ".join(cols), out[0], out[1]))

print()
print("arm : opponent mean loss per move by window (moves 1-60 / 61-120 / 121+), own mean loss same windows")
for a in arms:
    rows = [r for (aa, _), v in by.items() if aa == a for r in v if not r.get("trailing_pass") and r.get("loss") is not None]
    def m(lo, hi, ai):
        v = [max(0.0, r["loss"]) for r in rows if lo <= r["depth"] <= hi and bool(r["is_ai"]) == ai]
        return "%.2f" % st.mean(v) if v else "-"
    print("%-3s : opp %s / %s / %s | own %s / %s / %s" % (a, m(1, 60, False), m(61, 120, False), m(121, 999, False), m(1, 60, True), m(61, 120, True), m(121, 999, True)))
