"""劣勢の深さと逆転の集計（KataGo 不要・標準出力は ASCII のみ）。

使い方: python deficit_depth.py experiments/selfplay/<dir> [<dir> ...]
リードと勝率は AI 視点・AI の手番の直前。深さ＝1局で最も低かったリード。
"""
import collections, json, os, statistics as st, sys

BANDS = ((-1e9, -10), (-10, -5), (-5, -2.5), (-2.5, 0), (0, 5), (5, 15), (15, 1e9))
games, mv = {}, collections.defaultdict(list)
for i, d in enumerate(sys.argv[1:]):
    for g in map(json.loads, open(os.path.join(d, "games.jsonl"), encoding="utf-8")):
        games[(i, g["arm"], g["seed"])] = g
    for r in map(json.loads, open(os.path.join(d, "moves.jsonl"), encoding="utf-8")):
        if r.get("is_ai") and r.get("lead_before_ai") is not None:
            mv[(i, r["arm"], r["seed"])].append(r)
arms = sorted({k[:2] for k in games})
for a in arms:
    ks = sorted(k for k in games if k[:2] == a)
    print(f"\n== {a[1]} ({sys.argv[1:][a[0]]})")
    deep = []
    for k in ks:
        g, m = games[k], mv[k]
        w = min(m, key=lambda r: r["lead_before_ai"])
        behind = [r for r in m if r["lead_before_ai"] <= -2.5]
        last0 = max([r["depth"] for r in m if r["lead_before_ai"] < 0], default=0)
        deep.append((w["lead_before_ai"], g["result"], g["final_lead"]))
        print(f"  {k[2]} {g['rank']:8s} {g['ai_color']} {g['result']:4s} {g['end_reason']:11s} n={g['n_moves']:3d} deepest {w['lead_before_ai']:+6.1f} @{w['depth']:3d} (wr {100*w['wr_before_ai']:2.0f}%, min wr {100*min(r['wr_before_ai'] for r in m):2.0f}%) | turns<=-2.5 {len(behind):2d} | last behind @{last0:3d} | final {g['final_lead']:+6.1f}")
    for cut in (0, -3, -5, -8, -10, -15, -20):
        xs = [x for x in deep if x[0] <= cut]
        if xs:
            c = collections.Counter(x[1] for x in xs)
            print(f"  deepest <= {cut:3d}: {len(xs):2d}/{len(ks)} games -> {dict(c)}  min final {min(x[2] for x in xs):+.1f}")
print("\n== best-move rate / own loss / opponent loss by lead band (turns with depth > 12)")
for a in arms:
    for lo, hi in BANDS:
        rs = [r for k in games if k[:2] == a for r in mv[k] if r["depth"] > 12 and lo < r["lead_before_ai"] <= hi]
        if rs:
            print(f"  {a[1]:5s} ({lo if lo>-1e8 else '-inf'},{hi if hi<1e8 else 'inf'}] top1 {100*st.mean(r['match'] for r in rs):5.1f}% loss {st.mean(max(0, r['loss']) for r in rs):.2f} n={len(rs)}")
