"""難解＋ 第2世代 Task 1 の前後比較（KataGo 不要）: 旧コードの report_lowering_stock 結果と新コードの結果を、同じ局面（game, depth）で並べる。

    python v2_task1_compare.py 13 report-lowering-13-20261221.json report-lowering-13-v2t1-20261221.json
    python v2_task1_compare.py 19 --old report-lowering-19-smoke-20261221.json report-lowering-19a-20261221.json report-lowering-19b-20261221.json --new report-lowering-19a-v2t1-20261221.json report-lowering-19b-v2t1-20261221.json

腕の名前は 旧 off/on → o_off/o_on、新 off/on → n_off/n_on。OFF はコード上ビット同一なので n_off − o_off が探索の揺れの物差し。
局ごとの差の平均と、局を単位にしたブートストラップの 95% 区間を出す（report_lowering_agg.py と同じ式）。標準出力は ASCII のみ。
"""

import collections
import json
import random
import statistics as st
import sys

size = int(sys.argv[1])
W = {13: 50, 19: 110}[size]
if "--old" in sys.argv:
    i, j = sys.argv.index("--old"), sys.argv.index("--new")
    old_files, new_files = sys.argv[i + 1 : j], sys.argv[j + 1 :]
else:
    old_files, new_files = [sys.argv[2]], [sys.argv[3]]
old = [r for f in old_files for r in json.load(open(f, encoding="utf-8"))["rows"]]
new = [r for f in new_files for r in json.load(open(f, encoding="utf-8"))["rows"]]
key = lambda r: (r["game"], r["depth"])
O = {key(r): r for r in old}
rows = [(O[key(r)], r) for r in new if key(r) in O]


def arm(pair, a):
    o, n = pair
    r = o if a[0] == "o" else n
    return r, r["arms"][a[2:]]


def best(pair, a):
    r, x = arm(pair, a)
    return x["move"] == r["best"]


def met(pair, a):
    r, x = arm(pair, a)
    return r["met"].get(x["move"]) or {}


def acc(sel, a):
    num = den = 0.0
    for p in sel:
        r, _ = arm(p, a)
        loss = max(0, met(p, a).get("loss") or 0)
        w = max(0.05, min(1, max(r["cx"], loss / 4)))
        num += loss * w
        den += w
    return 100 * 0.75 ** (num / (den or 1e-6))


def boot(z):
    random.seed(1)
    b = sorted(st.mean(random.choices(z, k=len(z))) for _ in range(10000))
    return round(b[250], 1), round(b[9750], 1)


ARMS = ("o_off", "n_off", "o_on", "n_on")


def rep(name, sel, ci=True):
    if not sel:
        return
    g = collections.defaultdict(list)
    for p in sel:
        g[p[1]["game"]].append(p)
    print("==", name, len(g), "games", len(sel), "turns")
    for a in ARMS:
        t = [arm(p, a)[1]["t"] for p in sel]
        print(
            "  %-5s top1 %.1f%% acc %.1f | E/turn %.2f loss/turn %.2f | t med %.2f p95 %.2f"
            % (
                a,
                100 * sum(best(p, a) for p in sel) / len(sel),
                acc(sel, a),
                st.mean(met(p, a).get("e", 0) for p in sel),
                st.mean(max(0, met(p, a).get("loss") or 0) for p in sel),
                st.median(t),
                sorted(t)[int(len(t) * 0.95)],
            )
        )
    if ci:
        for a, b in (("n_off", "o_off"), ("n_on", "o_on"), ("o_on", "o_off"), ("n_on", "n_off")):
            x = [(sum(best(p, a) for p in v) - sum(best(p, b) for p in v)) / len(v) * 100 for v in g.values()]
            y = [acc(v, a) - acc(v, b) for v in g.values()]
            e = [st.mean(met(p, a).get("e", 0) - met(p, b).get("e", 0) for p in v) for v in g.values()]
            print(
                "  %s - %s top1 %+.1fpt %s acc %+.1f %s E/turn %+.2f"
                % (a, b, st.mean(x), boot(x), st.mean(y), boot(y), st.mean(e))
            )


rep("all", rows)
rep(f"depth<{W}", [p for p in rows if p[1]["depth"] < W])
rep(f"depth>={W}", [p for p in rows if p[1]["depth"] >= W])
rep("yose", [p for p in rows if p[1]["yose"]])
for lo, hi in ((-999, 0), (0, 6), (6, 10), (10, 20), (20, 50), (50, 999)):
    rep(f"lead {lo}..{hi}", [p for p in rows if lo <= p[1]["lead"] < hi], False)
print("kinds", {a: dict(collections.Counter(arm(p, a)[1]["kind"] for p in rows)) for a in ARMS})
sp = [p for p in rows if p[1]["arms"]["on"].get("surplus")]
print(
    "n_on turns with Surplus probes",
    len(sp),
    "| yose",
    sum(p[1]["yose"] for p in sp),
    "| reserve(surplus probe) lines",
    sum(p[1]["arms"]["on"].get("reserve_sp", 0) for p in rows),
    "| of which played via fallback",
    sum(p[1]["arms"]["on"]["kind"] == "fallback" for p in sp),
)


def destroys(m, b):
    if not m or not b:
        return False
    if b["e"] >= 0.5:
        return m["e"] < 0.7 * b["e"] - 1e-9
    return m["e"] < b["e"] - 0.2 - 1e-9 or m["find"] > 0.5 + 1e-9


for a in ("o_on", "n_on"):
    sel = [p for p in rows if not best(p, a) and arm(p, a)[1]["kind"] in ("fallback", "natural")]
    d = [p for p in sel if destroys(met(p, a), arm(p, a)[0]["met"].get(arm(p, a)[0]["best"]))]
    d1 = [p for p in d if (arm(p, a)[0]["met"].get(arm(p, a)[0]["best"]) or {}).get("e", 0) >= 1]
    print("%s fallback+natural swaps %d, trap-destroying %d (best E>=1: %d)" % (a, len(sel), len(d), len(d1)))
    mb = [(met(p, a) or {}, arm(p, a)[0]["met"].get(arm(p, a)[0]["best"]) or {}) for p in sel]
    easy = sum(1 for m, b in mb if m.get("find", 0) > 0.5 + 1e-9)
    easy_t = sum(1 for m, b in mb if m.get("find", 0) > 0.5 + 1e-9 and b.get("e", 0) >= 0.5)
    d13 = sum(1 for m, b in mb if b.get("e", 0) >= 0.5 and m.get("e", 0) < 0.5 * min(b["e"], 2.5) - 1e-9)
    band = [sum(1 for m, b in mb if lo < m.get("find", 0) <= hi) for lo, hi in ((-1, 0.25), (0.25, 0.5), (0.5, 9))]
    avg = lambda k, w: (sum(x[w].get(k, 0) for x in mb) / len(mb)) if mb else float("nan")
    print("    find>0.5 (easy) %d (best E>=0.5: %d) | find <=.25/.25-.5/>.5 = %d/%d/%d | E<0.5*min(bestE,2.5) %d"
          " | pick E %.2f find %.2f loss %.2f vs best E %.2f find %.2f"
          % (easy, easy_t, *band, d13, avg("e", 0), avg("find", 0), avg("loss", 0), avg("e", 1), avg("find", 1)))
