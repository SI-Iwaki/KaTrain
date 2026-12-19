"""自己対局の出力から、序盤のリードの推移と「劣勢になったか」をアームごとに集計する（KataGo 不要）。

使い方: python deficit_report.py experiments/selfplay/<dir> [--until 50] [--base A]
リードは AI 視点・AI の手番の直前の値。behind(x) は手数 < until の AI の手番で一度でも リード <= -x になった局の割合、
turns<=-1 は リード <= -1 の手番の割合、paid は試作が打った手（Deficit: played）の回数・損・9段 hp。標準出力は ASCII のみ。
"""
import argparse
import collections
import json
import math
import os
import re
import statistics as st

ap = argparse.ArgumentParser()
ap.add_argument("dir")
ap.add_argument("--until", type=int, default=50)
ap.add_argument("--base", default="A")
args = ap.parse_args()
RE = re.compile(r"Deficit: played (\S+) \((\w+), lead ([-\d.]+) -> ([-\d.]+), vloss=([-\d.]+), E=([-\d.]+), find_hp=([-\d.]+), own_hp=([-\d.]+)\)")
leads, opp_loss, games = collections.defaultdict(list), collections.defaultdict(float), {}
for ln in open(os.path.join(args.dir, "games.jsonl"), encoding="utf-8"):
    r = json.loads(ln)
    games[(r["arm"], r["seed"])] = r
for ln in open(os.path.join(args.dir, "moves.jsonl"), encoding="utf-8"):
    r = json.loads(ln)
    if r.get("is_ai") and r["depth"] <= args.until and r.get("lead_before_ai") is not None:
        leads[(r["arm"], r["seed"])].append((r["depth"], r["lead_before_ai"]))
fires = {}
for k, g in games.items():
    f = os.path.join(args.dir, "logs", f"{k[0]}_{k[1]}_{g['ai_color']}.log")
    fires[k] = [(m[2], *map(float, m.groups()[2:])) for m in RE.finditer(open(f, encoding="utf-8", errors="replace").read())] if os.path.exists(f) else []


def mean_ci(xs):
    if len(xs) < 2:
        return "%+.2f" % (xs[0] if xs else float("nan"))
    return "%+.2f [%+.2f,%+.2f]" % (st.mean(xs), st.mean(xs) - 1.96 * st.stdev(xs) / math.sqrt(len(xs)), st.mean(xs) + 1.96 * st.stdev(xs) / math.sqrt(len(xs)))


arms = sorted({k[0] for k in games})
rk = {k[1]: games[k]["rank"] for k in games}
for a in arms:
    ks = sorted(k for k in games if k[0] == a and leads[k])
    L = {k: [x for _d, x in leads[k]] for k in ks}
    print(f"\n== {a}: {len(ks)} games")
    for grp in ["all"] + sorted(set(rk.values())):
        g = [k for k in ks if grp in ("all", games[k]["rank"])]
        if not g:
            continue
        mins, last = [min(L[k]) for k in g], [L[k][-1] for k in g]
        n = len(g)
        fs = [f for k in g for f in fires[k]]
        print(f"  {grp:8s} min lead mean {st.mean(mins):+.1f} | behind: <=-1 {sum(m <= -1 for m in mins)}/{n} <=-2 {sum(m <= -2 for m in mins)}/{n} <=-3 {sum(m <= -3 for m in mins)}/{n} <=-5 {sum(m <= -5 for m in mins)}/{n}"
              f" | turns<=-1 {100 * sum(x <= -1 for k in g for x in L[k]) / sum(len(L[k]) for k in g):.0f}% | last lead {st.mean(last):+.1f} | worst {min(mins):+.1f}"
              + (f" | paid {len(fs) / n:.1f}/game loss {st.mean(f[3] for f in fs):.2f} E {st.mean(f[4] for f in fs):.2f} find {st.median(f[5] for f in fs):.2f} hp med {st.median(f[6] for f in fs):.2f} {dict(collections.Counter(f[0] for f in fs))}" if fs else ""))
    for k in ks:
        ex = games[k].get("opponent_stats", {}).get("book_exit_depth", games[k].get("book_exit_depth"))
        print(f"    {k[1]} {games[k]['rank']:8s} {games[k]['ai_color']} " + " ".join(f"{x:+.0f}" for x in L[k][4:]) + (f"  book exit {ex}" if ex is not None else ""))
if args.base in arms:
    for a in arms:
        if a == args.base:
            continue
        s = [k[1] for k in games if k[0] == a and leads[k] and leads[(args.base, k[1])]]
        lead = lambda arm, x: [v for _d, v in leads[(arm, x)]]
        print(f"\n{a} - {args.base} (paired, n={len(s)}): min lead {mean_ci([min(lead(a, x)) - min(lead(args.base, x)) for x in s])} | last lead {mean_ci([lead(a, x)[-1] - lead(args.base, x)[-1] for x in s])}")
