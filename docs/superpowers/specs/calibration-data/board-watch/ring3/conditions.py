"""ユーザー案（2026-12-25）の「9段でも迷う局面」の条件を、下調べと同じ開発側の対局だけで考慮時間と比べる。usage: conditions.py 13|9
閾値は結果を見る前に固定: 有力手 = 損 0.5 目以内かつ 9段の確率 5% 以上／罠の手 = 9段の確率 10% 以上かつ損 3 目以上"""
import contextlib, io, random, sys
from pathlib import Path
size = int(sys.argv[1])
with contextlib.redirect_stdout(io.StringIO()): exec(Path(__file__).with_name("peek.py").read_text(encoding="utf-8"))
V = {(str(r["id"][0]), r["id"][1]): r["val"] for r in rows}
for x in Y:
    v = V[(str(x["gi"]), x["p"])]; b = max(v.values()); L = {m: b - s for m, s in v.items() if m != "pass"}; hp = x["hp"]
    x["good"] = sum(l <= 0.5 for l in L.values()); x["goodh"] = sum(l <= 0.5 and hp.get(m, 0) >= 0.05 for m, l in L.items())
    x["trap"] = max([l for m, l in L.items() if hp.get(m, 0) >= 0.10] or [0]); x["toploss"] = L.get(x["top"], 9.0)
    x["green"] = x["act"] == x["top"] and x["th"] >= 0.8 and x["loss"] is not None and x["loss"] <= 2; x["red"] = x["th"] < 0.45 and x["E"] >= 0.3
ids = sorted({(x["gi"], x["side"]) for x in Y}, key=str); by = {i: [x for x in Y if (x["gi"], x["side"]) == i] for i in ids}; random.seed(5)
B = [[x for i in random.choices(ids, k=len(ids)) for x in by[i]] for _ in range(200)]; lg = lambda S: sum(x["r"] >= 2 for x in S) / len(S)
print(f"{size}x{size} dev turns {len(Y)} base long {lg(Y):.0%}")


def row(lab, f):
    S = [x for x in Y if f(x)]
    if len(S) < 25: return print(f"  {lab:58s} n={len(S)}")
    d = sorted(lg([x for x in b if f(x)] or b) - lg(b) for b in B); print(f"  {lab:58s} n={len(S):4d} ({len(S)/len(Y):4.0%}) long {lg(S):4.0%} ({lg(S)-lg(Y):+.0%} [{d[5]:+.0%},{d[194]:+.0%}]) fast {sum(x['r']<=1 for x in S)/len(S):4.0%}")


row("R1 red (scattered: p1<.45 & E>=.3)", lambda x: x["red"]); row("R0 red (E>=1.5)", lambda x: x["E"] >= 1.5)
print(" 1+2: several good moves, small differences"); [row(f"good moves (loss<=.5, any hp) = {a}{'+' if a==5 else ''}", lambda x: x["good"] == a or (a == 5 and x["good"] > 5)) for a in (1, 2, 3, 4, 5)]
[row(f"good moves a 9d would play (hp>=5%) = {a}{'+' if a==4 else ''}", lambda x: x["goodh"] == a or (a == 4 and x["goodh"] > 4)) for a in (0, 1, 2, 3, 4)]
row("scattered but nothing to lose (p1<.45 & E<.3)", lambda x: x["th"] < .45 and x["E"] < .3)
print(" 3: first instinct differs from best"); row("first instinct = best", lambda x: x["top"] == x["best"]); row("first instinct != best", lambda x: x["top"] != x["best"]); row("first instinct != best, costs >=1", lambda x: x["top"] != x["best"] and x["toploss"] >= 1)
print(" 4: tempting big mistake"); row("a move with hp>=10% loses >=3", lambda x: x["trap"] >= 3); row("first instinct itself loses >=3", lambda x: x["toploss"] >= 3)
print(" what each adds outside R1 red (not green, not red)"); N = lambda x: not x["red"] and not x["green"]
row("rest of normal", N)
for lab, f in (("+ E>=1.5 (old red)", lambda x: x["E"] >= 1.5), ("+ trap hp>=10% loses >=3", lambda x: x["trap"] >= 3), ("+ first instinct != best, costs >=1", lambda x: x["top"] != x["best"] and x["toploss"] >= 1), ("+ 3 or more good moves (hp>=5%)", lambda x: x["goodh"] >= 3), ("+ 2 or more good moves (hp>=5%)", lambda x: x["goodh"] >= 2), ("+ scattered, nothing to lose", lambda x: x["th"] < .45), ("+ p1 .45-.60", lambda x: x["th"] < .6), ("+ p1 .45-.60 & E>=.3", lambda x: x["th"] < .6 and x["E"] >= .3), ("+ p1 .45-.60 & trap", lambda x: .45 <= x["th"] < .6 and x["trap"] >= 3), ("+ p1>=.60 & trap", lambda x: x["th"] >= .6 and x["trap"] >= 3)): row("  " + lab, lambda x: N(x) and f(x))
