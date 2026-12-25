"""計画の手順4: 19路の実戦を読み直した結果に規則を当て、色の配分を出す（R2・R1w は holdout.py の説明と同じ）。
R1s の「探索での逆転」（結果を見る前に固定 2026-12-25）: raw policy の1位の手が探索の最善手と違い、損が 1.0 目以上 → 緑でなければ赤"""
import collections, json, os, statistics as st, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[6]; D = ROOT / "experiments/selfplay/ring3"
os.environ["KIVY_NO_ARGS"] = "1"; sys.path.insert(0, str(ROOT))
COL = "ABCDEFGHJKLMNOPQRST"; idx = lambda m: (19 - int(m[1:])) * 19 + COL.index(m[0]); gtp = lambda p: COL[p % 19] + str(19 - p // 19)
BANDS = ((1, 7), (8, 15), (16, 29), (30, 59), (60, 999)); RULES = ("R0", "R1", "R1c", "R1r", "R1s", "R2", "R1w")


def load(hps=None):
    """hps を渡すと 9段の確率だけ差し替える（{(gid, i): hp}・揺れの確認用）"""
    from katrain.core.ai import enigma9_expected_punish, enigma9_reply_table
    out = []
    for r in map(json.loads, open(D / "reread19.jsonl")):
        hp, pl, act = (hps or {}).get((r["gid"], r["i"]), r["hp"]), "BW"[r["ai"]], r["ring"][0]; sg = 1 if pl == "B" else -1
        of = lambda m: max(0.0, hp[361] if m == "pass" else hp[idx(m)])
        reps, _ = enigma9_reply_table(r["mi"], pl); E, C = enigma9_expected_punish(reps, of)
        mi = sorted(r["mi"], key=lambda m: m["order"]); best, s0 = mi[0]["move"], sg * mi[0]["scoreLead"]
        rel = {m["move"]: s0 - sg * m["scoreLead"] for m in mi}; alt = [rel[m["move"]] for m in mi[1:] if m["visits"] >= 10]
        L = {x["gtp"]: x["loss"] for x in reps}; top = max(range(361), key=lambda p: hp[p]); Cb = sum(of(m) for m in L if m != "pass"); U = max(0, 1 - of("pass") - Cb)
        Ec = (sum(of(m) * min(8, l) for m, l in L.items() if m != "pass") + U * 2.5) / max(1e-6, Cb + U)
        raw = gtp(max(range(361), key=lambda p: r["pol"][p]))
        out.append(dict(gid=r["gid"], i=r["i"], t=r["t"] + 1, act=act, ring=r["ring"], ai=r["ai"], E=E, Ec=Ec, cov=C, top=gtp(top), th=hp[top], ha=of(act), best=best, gap=min(alt) if alt else None, loss=L.get(act), rawtop=raw, rawloss=L.get(raw), trap=max([l for m, l in L.items() if m != "pass" and of(m) >= 0.10] or [0]), good=sum(l <= 0.5 and of(m) >= 0.05 for m, l in L.items() if m != "pass")))
    return out


def rule(n, x):
    if n == "R0":
        if x["E"] >= 1.5: return "hard"
        return "obv" if x["act"] == x["best"] == x["top"] and x["th"] >= 0.8 and (x["gap"] is None or x["gap"] >= 1.0) else "norm"
    if x["act"] == x["top"] and x["th"] >= 0.8 and x["loss"] is not None and x["loss"] <= 2.0: return "obv"
    if x["th"] < 0.45 and (x["Ec"] if n == "R1c" else x["E"]) >= 0.3: return "hard"
    if n == "R2" and x["th"] < 0.60 and x["trap"] >= 3: return "hard"
    if n == "R1w" and x["th"] < 0.60 and x["E"] >= 0.3: return "hard"
    if n == "R1r" and x["ha"] < 0.04: return "hard"
    if n == "R1s" and x["rawtop"] != x["best"] and x["rawloss"] is not None and x["rawloss"] >= 1.0: return "hard"
    return "norm"


if __name__ == "__main__":
    X = load(); n = len(X); print("turns", n, "games", len({x["gid"] for x in X}))
    d = [abs(x["th"] - x["ring"][4]) for x in X]; print(f"check vs log: top_hp diff p50 {st.median(d):.3f} p95 {sorted(d)[int(.95*n)]:.3f} max {max(d):.3f} within .09 {sum(a<=.09 for a in d)/n:.1%} | same top move {sum(x['top']==x['ring'][3] for x in X)/n:.1%} | R0 kind agrees {sum(rule('R0',x)==x['ring'][1] for x in X)/n:.1%}")
    e = [(x["E"], x["ring"][2]) for x in X if x["ring"][2] is not None]; print(f"  E diff p50 {st.median(abs(a-b) for a,b in e):.2f} p90 {sorted(abs(a-b) for a,b in e)[int(.9*len(e))]:.2f} | confusion", dict(collections.Counter((x["ring"][1], rule("R0", x)) for x in X)))
    for r in RULES:
        c = [rule(r, x) for x in X]; g = collections.defaultdict(list); [g[x["gid"]].append(k) for x, k in zip(X, c)]
        print(f"{r:4s} hard {c.count('hard')/n:4.0%} obv {c.count('obv')/n:4.0%} | hard/obv by AI turn", *(f"{a}-{b}: {sum(k=='hard' for k in s)/len(s):.0%}/{sum(k=='obv' for k in s)/len(s):.0%} (n{len(s)})" for a, b in BANDS for s in [[k for x, k in zip(X, c) if a <= x["t"] <= b]]), f"| per game hard {min(k.count('hard')/len(k) for k in g.values()):.0%}-{max(k.count('hard')/len(k) for k in g.values()):.0%}")
    if (D / "noise19.jsonl").exists():
        N = [json.loads(l) for l in open(D / "noise19.jsonl")]; V = [X] + [load({(r["gid"], r["i"]): r["hp"][k] for r in N}) for k in (0, 1)]
        q95 = lambda a: sorted(a)[int(0.95 * len(a))]
        for lab, A, B in (("reread vs run1", V[0], V[1]), ("run1 vs run2", V[1], V[2])):
            w = [abs(a["th"] - b["th"]) for a, b in zip(A, B)]; print(f"noise {lab}: top_hp diff p50 {st.median(w):.3f} p95 {q95(w):.3f} max {max(w):.3f} within .09 {sum(a<=.09 for a in w)/n:.1%} same top {sum(a['top']==b['top'] for a,b in zip(A,B))/n:.1%} | same colour", *(f"{r} {sum(rule(r,a)==rule(r,b) for a,b in zip(A,B))/n:.1%}" for r in RULES), "| red<->green", sum({rule("R1", a), rule("R1", b)} == {"hard", "obv"} for a, b in zip(A, B)))
    for r in RULES[2:]: print("changed vs R1:", r, f"{sum(rule(r,x)!=rule('R1',x) for x in X)/n:.1%}")
    for a in ("hard", "obv"): print("R0", a, "->", dict(collections.Counter(rule("R1", x) for x in X if rule("R0", x) == a)), "| R1", a, "<-", dict(collections.Counter(rule("R0", x) for x in X if rule("R1", x) == a)))
    print("chosen move not searched:", sum(x["loss"] is None for x in X), "| green lost to loss>2:", sum(x["act"] == x["top"] and x["th"] >= .8 and (x["loss"] is None or x["loss"] > 2) for x in X))
