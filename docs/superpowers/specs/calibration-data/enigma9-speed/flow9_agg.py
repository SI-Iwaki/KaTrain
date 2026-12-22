"""flow9.py の結果の集計。使い方: python flow9_agg.py <結果のディレクトリ>"""
import glob, json, statistics as st, sys
rows = [r for f in sorted(glob.glob(sys.argv[1] + "/*_[BW]*.json")) for r in json.load(open(f))]
def line(name, s):
    if not s: return
    t = sorted(r["root"] + r["gen"] for r in s); g = [r["gen"] for r in s]
    print(f"  {name:26s} n={len(s):3d} total mean {st.mean(t):.2f} med {st.median(t):.2f} p90 {t[int(len(t)*.9)]:.2f} max {t[-1]:.2f} | decide mean {st.mean(g):.2f} max {max(g):.2f} | >=2s {sum(x >= 2 for x in t)}")
for think in (3.0, 0.8):
    for arm in ("old", "new19", "new"):
        s = [r for r in rows if r["arm"] == arm and r["think"] == think]
        if not s: continue
        print(f"THINK {think} {arm}"); firsts = [r for r in s if r["prev"] is None]; rest = [r for r in s if r["prev"]]
        line("first turn", firsts); line("the rest", rest)
        line("  probe after probe", [r for r in rest if r["kind"] == "probe" and r["prev"] == "probe"])
        line("  probe after direct", [r for r in rest if r["kind"] == "probe" and r["prev"] == "direct"])
        line("  direct", [r for r in rest if r["kind"] == "direct"]); line("  confirmed", [r for r in rest if r["confirm"]])
