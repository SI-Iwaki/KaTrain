"""序盤の劣勢オプションの A/B を終局まで集計する（KataGo 不要・標準出力は ASCII のみ）。

使い方: python deficit_outcome.py experiments/selfplay/<dir> [--until 50]
リードと勝率は AI 視点・AI の手番の直前。after は手数 > until の手番だけ。
"""
import argparse, collections, json, math, os, re, statistics as st

ap = argparse.ArgumentParser()
ap.add_argument("dir")
ap.add_argument("--until", type=int, default=50)
a = ap.parse_args()
RE = re.compile(r"Deficit: played (\S+) \((\w+), lead ([-\d.]+) -> ([-\d.]+), vloss=([-\d.]+), E=([-\d.]+), find_hp=([-\d.]+), own_hp=([-\d.]+)\) instead of (\S+) \(hp ([-\d.]+)")
games = {(r["arm"], r["seed"]): r for r in map(json.loads, open(os.path.join(a.dir, "games.jsonl"), encoding="utf-8"))}
mv = collections.defaultdict(list)
for r in map(json.loads, open(os.path.join(a.dir, "moves.jsonl"), encoding="utf-8")):
    if r.get("is_ai") and r.get("lead_before_ai") is not None:
        mv[(r["arm"], r["seed"])].append(r)


def at(k, n):
    xs = [r["lead_before_ai"] for r in mv[k] if r["depth"] <= n]
    return xs[-1] if mv[k][-1]["depth"] >= n - 3 else None


out, arms = {}, sorted({k[0] for k in games})
for arm in arms:
    print(f"\n== {arm}")
    for k in sorted(k for k in games if k[0] == arm):
        g, m = games[k], mv[k]
        wr = min(m, key=lambda r: r["wr_before_ai"])
        late = [r for r in m if r["depth"] > a.until]
        behind = [r["depth"] for r in m if r["lead_before_ai"] < 3]
        o = out[k] = dict(
            minwr=wr["wr_before_ai"], l75=at(k, 75), l100=at(k, 100), late=min(r["lead_before_ai"] for r in late),
            safe=max(behind), top_open=st.mean(r["match"] for r in m if r["depth"] <= a.until), top_late=st.mean(r["match"] for r in late),
            top=st.mean(r["match"] for r in m), final=g["final_lead"])
        f = lambda x: "  -  " if x is None else f"{x:+5.1f}"
        print(f"  {k[1]} {g['rank']} {g['ai_color']} {g['result']:4s} n={g['n_moves']:3d} min wr {o['minwr']*100:4.0f}% @{wr['depth']:3d} | lead@75 {f(o['l75'])} @100 {f(o['l100'])} final {o['final']:+6.1f} | min after {a.until} {o['late']:+5.1f} | last <+3 @{o['safe']:3d} | top1 {100*o['top_open']:.0f}/{100*o['top_late']:.0f}/{100*o['top']:.0f}")
    for grp in ["all"] + sorted({g["rank"] for g in games.values()}):
        ks = [k for k in out if k[0] == arm and grp in ("all", games[k]["rank"])]
        mean = lambda key: st.mean([out[k][key] for k in ks if out[k][key] is not None] or [float("nan")])  # 13路は 100 手前に終わる局が多い
        mm = [out[k]["minwr"] for k in ks]
        print(f"  {grp:8s} n={len(ks)} min wr mean {100*st.mean(mm):.0f}% worst {100*min(mm):.0f}% <40% {sum(x<.4 for x in mm)} <30% {sum(x<.3 for x in mm)} <20% {sum(x<.2 for x in mm)} | lead@75 {mean('l75'):+.1f} @100 {mean('l100'):+.1f} final min {min(out[k]['final'] for k in ks):+.1f} | after: <=-2 {sum(out[k]['late']<=-2 for k in ks)} worst {min(out[k]['late'] for k in ks):+.1f} | last<+3 median {st.median(out[k]['safe'] for k in ks)} max {max(out[k]['safe'] for k in ks)} | top1 open/late/all {100*mean('top_open'):.1f}/{100*mean('top_late'):.1f}/{100*mean('top'):.1f}")
for arm in arms[1:]:
    for key in ("minwr", "l75", "l100", "top_open", "top_late", "top"):
        d = [out[(arm, s)][key] - out[(arms[0], s)][key] for x, s in games if x == arm and (arms[0], s) in out and out[(arm, s)][key] is not None and out[(arms[0], s)][key] is not None]
        h = 2.07 * st.stdev(d) / math.sqrt(len(d))
        print(f"{arm}-{arms[0]} {key}: {st.mean(d):+.3f} [{st.mean(d)-h:+.3f},{st.mean(d)+h:+.3f}] n={len(d)}")
fires, guard, forced, hold, none_ = [], 0, 0, 0, 0
for k, g in games.items():
    p = os.path.join(a.dir, "logs", f"{k[0]}_{k[1]}_{g['ai_color']}.log")
    t = open(p, encoding="utf-8", errors="replace").read()
    if k[0] != arms[0]:
        fires += [(k[1], m[0], m[1], *map(float, m.groups()[2:8]), m[9], float(m[10])) for m in RE.finditer(t)]
        guard += t.count("Deficit: guard dropped"); hold += t.count("Deficit: hold"); none_ += t.count("Deficit: none"); forced += len(re.findall(r"Deficit: none \(\S+ is a near-forced", t))
    elif "Deficit:" in t:
        print("BASE ARM HAS DEFICIT LINES", p)
if fires:
    hp = sorted(f[8] for f in fires); ls = [f[5] for f in fires]
    print(f"\nfires {len(fires)} ({len(fires)/sum(k[0]!=arms[0] for k in games):.1f}/game) loss mean {st.mean(ls):.2f} max {max(ls):.2f} >=3 {sum(x>=3 for x in ls)} >=4 {sum(x>=4 for x in ls)} | own_hp median {st.median(hp):.3f} min {hp[0]:.3f} <10% {sum(x<.1 for x in hp)} | lead>=6 {sum(f[3]>=6 for f in fires)} | guard {guard} hold {hold} none {none_} (forced {forced})")
    print("guard violated:", [f for f in fires if f[10] >= .5 and f[8] < .15])
    print("lowest hp:", sorted(fires, key=lambda f: f[8])[:6])
    print("biggest loss:", sorted(fires, key=lambda f: -f[5])[:6])
for arm in arms:
    w = sorted(r["strategy_s"] for k in mv if k[0] == arm for r in mv[k] if r["depth"] <= a.until and r.get("strategy_s") is not None)
    print(f"{arm} strategy_s until {a.until}: mean {st.mean(w):.2f} p95 {w[int(.95*len(w))]:.2f} max {w[-1]:.2f} n={len(w)}")
