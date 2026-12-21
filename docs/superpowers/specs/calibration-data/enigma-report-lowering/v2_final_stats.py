"""難解＋第2世代 Task 5: report_lowering_stock の結果から、束の効果（on − off2・on − off）と経路別の指標を並べる（KataGo 不要・ASCII 出力）。

    python v2_final_stats.py 13 OLD.json TASK3.json FINAL.json
    python v2_final_stats.py 19 OLD_a.json+OLD_b.json TASK3.json   （+ でつないだファイルは 1 本として読む）
局ごとの差の平均と、局を単位にしたブートストラップの 95% 区間（report_lowering_agg.py と同じ式）。
"""
import json
import random
import statistics as st
import sys

size = int(sys.argv[1])
W = {13: 50, 19: 110}[size]


def load(spec):
    rows = []
    for f in spec.split("+"):
        rows += json.load(open(f, encoding="utf-8"))["rows"]
    return rows


def best(r, a):
    return r["arms"][a]["move"] == r["best"]


def met(r, a):
    return r["met"].get(r["arms"][a]["move"]) or {}


def boot(vals, n=2000):
    rnd = random.Random(0)
    ms = sorted(st.mean(rnd.choice(vals) for _ in vals) for _ in range(n))
    return "(%+.1f, %+.1f)" % (ms[int(0.025 * n)], ms[int(0.975 * n)])


def diff(rows, a, b):
    g = {}
    for r in rows:
        g.setdefault(r["game"], []).append(r)
    x = [(sum(best(r, a) for r in v) - sum(best(r, b) for r in v)) / len(v) * 100 for v in g.values()]
    return "%+.1fpt %s" % (st.mean(x), boot(x))


for spec in sys.argv[2:]:
    R = load(spec)
    print(f"#### {spec}  turns {len(R)}")
    for name, sel in (("all", R), ("window", [r for r in R if r["depth"] < W]), ("after", [r for r in R if r["depth"] >= W])):
        if not sel:
            continue
        arms = [a for a in ("off", "off2", "on") if a in sel[0]["arms"]]
        tops = " ".join("%s %.1f%%" % (a, 100 * sum(best(r, a) for r in sel) / len(sel)) for a in arms)
        print(f"  {name:6s} n={len(sel):3d} {tops} | on-off2 {diff(sel, 'on', 'off2') if 'off2' in arms else '-'} | on-off {diff(sel, 'on', 'off')}")
    on = [r for r in R if r["arms"]["on"]["kind"] in ("underdog",)]
    hp = sorted(met(r, "on").get("hp", 0) for r in on)
    print(f"  underdog plays {len(on)} | hp<1% {sum(h < 0.01 for h in hp)} hp<10% {sum(h < 0.10 for h in hp)} | hp {[round(h, 3) for h in hp]}")
    de = [met(r, "on") for r in R if r["arms"]["on"]["kind"] == "deficit"]
    de = [m for m in de if m]
    print(f"  deficit plays {len(de)} | find>=0.5 {sum(m['find'] >= 0.5 for m in de)} | E {st.mean(m['e'] for m in de):.2f}"
          f" | loss {st.mean(max(0, m.get('loss') or 0) for m in de):.2f} | hp med {st.median(m['hp'] for m in de):.3f}")
    br = 0
    for r in R:
        k = r["arms"]["on"]["kind"]
        b = (r["met"].get(r["best"]) or {}).get("e")
        m = met(r, "on")
        if k in ("fallback", "natural", "deficit") and b is not None and b >= 1.0 and m and m["e"] < 0.7 * b:
            br += 1
    tr = [met(r, "on") for r in R if r["arms"]["on"]["kind"] == "trap"]
    tr = [m for m in tr if m]
    print(f"  breaks (fallback/natural/deficit, best_E>=1, E<0.7 best_E) {br} | trap n {len(tr)} hp<5% {sum(m['hp'] < 0.05 for m in tr)}"
          f" hp<2% {sum(m['hp'] < 0.02 for m in tr)} mean hp {st.mean(m['hp'] for m in tr):.3f}"
          f" | E/turn on {st.mean((met(r, 'on').get('e') or 0) for r in R):.2f} off2 {st.mean((met(r, 'off2').get('e') or 0) for r in R) if 'off2' in R[0]['arms'] else float('nan'):.2f}")
    keep = {13: (0.50, 2.5), 19: (0.60, 3.0)}[size]  # TRAP_KEEP_13 / _19 の ratio・e_cap（合意で緩めた基準）
    for kind in ("deficit", "fallback", "natural", "underdog", "trap"):
        ms = []
        for r in R:
            if r["arms"]["on"]["kind"] != kind or not met(r, "on"):
                continue
            ms.append((met(r, "on"), (r["met"].get(r["best"]) or {}).get("e")))
        if not ms:
            continue
        b07 = sum(b is not None and b >= 1.0 and m["e"] < 0.7 * b for m, b in ms)
        bkp = sum(b is not None and b >= 0.5 and m["e"] < keep[0] * min(b, keep[1]) for m, b in ms)
        print(f"    {kind:9s} n {len(ms):3d} E {st.mean(m['e'] for m, _b in ms):.2f} find {st.mean(m['find'] for m, _b in ms):.3f}"
              f" find>=0.5 {sum(m['find'] >= 0.5 for m, _b in ms):2d} >=0.7 {sum(m['find'] >= 0.7 for m, _b in ms):2d}"
              f" | break(bestE>=1,E<0.7b) {b07:2d} break(TRAP_KEEP_{size}) {bkp:2d} | hp<1% {sum(m['hp'] < 0.01 for m, _b in ms)}")

