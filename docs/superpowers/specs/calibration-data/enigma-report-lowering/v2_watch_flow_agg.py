"""v2_watch_flow.py の出力を、腕（old / new）× 手番の種類で集計する（KataGo 不要・標準出力は ASCII のみ）。

使い方: python v2_watch_flow_agg.py <出力.json>
root = 相手の着手 → 通常解析の完了（先読みが当たると短い）、gen = 着手決定（generate_move）、total = 両方。
prev は直前の AI の手番の経路（ring_decision）。deficit = 序盤の劣勢、swap = 最善手の差し替え（kind=natural, phase=deficit swap）、
open-nat = 序盤の自然な手（kind=natural, phase=opening）。Task 4 が先読みを足したのはこの 3 つの直後の手番。
"""
import json
import statistics as st
import sys

rows = json.load(open(sys.argv[1], encoding="utf-8"))


def route(rd):
    if not rd:
        return "none"
    k, ph = rd.get("kind"), rd.get("phase")
    if k == "deficit":
        return "deficit"
    if k == "natural" and ph == "deficit swap":
        return "swap"
    if k == "natural" and ph == "opening":
        return "open-nat"
    return str(k)


def q(xs):
    xs = sorted(xs)
    return "med %.2f p90 %.2f max %.2f" % (st.median(xs), xs[int(len(xs) * 0.9)] if len(xs) > 1 else xs[0], xs[-1])


def line(label, s):
    if not s:
        return
    tot = [r["root"] + r["gen"] for r in s]
    print(f"  {label:22s} n={len(s):3d} total {q(tot)} | root {q([r['root'] for r in s])} | gen {q([r['gen'] for r in s])}"
          f" | root<0.3 {100 * sum(r['root'] < 0.3 for r in s) / len(s):3.0f}% | >=2s {sum(t >= 2 for t in tot)}")


for arm in ("old", "new"):
    a = [r for r in rows if r["arm"] == arm]
    print(f"== {arm}: {len(a)} turns, files {sorted(set(r['f'] for r in a))}")
    line("all", a)
    for kind in ("obvious", "normal", "hard"):
        line("ring " + kind, [r for r in a if r["kind"] == kind])
    task4 = [r for r in a if route(r.get("prev")) in ("deficit", "swap", "open-nat")]
    line("after deficit/swap/nat", task4)
    line("  of which hard", [r for r in task4 if r["kind"] == "hard"])
    line("after other routes", [r for r in a if r not in task4])
    for p in sorted({route(r.get("prev")) for r in a}):
        line("after " + p, [r for r in a if route(r.get("prev")) == p])
    print("  own route counts:", {p: sum(route(r.get("rd")) == p for r in a) for p in sorted({route(r.get("rd")) for r in a})})
