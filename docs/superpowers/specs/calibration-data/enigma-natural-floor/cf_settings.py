"""損失上限の設定（max_loss / large_lead_max_loss）と自然さの床を、ログの Score 行で掛け直す反実仮想（KataGo 不要）。

使い方: python cf_settings.py e19.json M L [floor]
  M, L = 仮定する max_loss / large_lead_max_loss（例: 既定 2 8）。target は 2 固定（19路のユーザー設定と同じ）。
  非消費モードの手番: cap = min(M, 元の cap)・cost_weight 1。
  消費モードの手番（Spend 行あり）: budget = lead − 2、budget > M なら cap = min(L, budget)・cw = M / budget、
  そうでなければ cap = M・cw = 1。net は (cw_old − cw_new)·max(0, vloss) だけ動かす。cap を超えた候補は除外。
出力: 外し回数・選んだ手の vloss / E の合計・自手 hp < 0.5% / < 2% の外しの数（全局合計と局あたり）。
"""

import json
import sys
from collections import defaultdict

rows = json.load(open(sys.argv[1], encoding="utf-8"))
M, L = float(sys.argv[2]), float(sys.argv[3])
floor = float(sys.argv[4]) if len(sys.argv) > 4 else 0.0
only = sys.argv[5] if len(sys.argv) > 5 else ""
TARGET = 2.0


def choose(scored, best, slack, local, min_de=0.2, cheap=0.3):
    b = scored.get(best)
    if b is None:
        return None
    ch = {g: s for g, s in scored.items() if g != best}
    ch = {g: s for g, s in ch.items() if s["E"] - b["E"] >= min_de - 1e-9 or s["vloss"] <= cheap + 1e-9}
    if not ch:
        return None
    top = max(ch.items(), key=lambda kv: (kv[1]["net"], -kv[1]["vloss"]))
    if local:
        band = {g: s for g, s in ch.items() if s["net"] >= top[1]["net"] - slack}
        pick = max(band.items(), key=lambda kv: (kv[1]["prox"], kv[1]["net"], -kv[1]["vloss"]))
    else:
        pick = top
    return pick[0] if pick[1]["net"] >= b["net"] - 1e-9 else None


games = set()
tot = defaultdict(float)
replay_ok = replay_n = 0
for r in rows:
    if only and only not in r["file"]:
        continue
    if r["kind"] not in ("deviate", "best") or r.get("best") not in r["scores"] or "cap" not in r:
        continue
    games.add(r["file"])
    sc = r["scores"]
    local = any(s["prox"] < 0.999 for s in sc.values())
    logged = None if r["kind"] == "best" else r["move"]
    replay_n += 1
    replay_ok += choose(sc, r["best"], 0.3, local) == logged
    cw_old = r.get("cw", 1.0)
    if "cw" in r:
        budget = r["lead"] - TARGET
        if budget > M:
            cap, cw = max(M, min(L, budget)), M / budget
        else:
            cap, cw = M, 1.0
    else:
        cap, cw = min(M, r["cap"]), 1.0
    new = {}
    for g, s in sc.items():
        if g != r["best"] and (s["vloss"] > cap + 1e-9 or s["own_hp"] < floor):
            continue
        s2 = dict(s)
        s2["net"] = s["net"] + (cw_old - cw) * max(0.0, s["vloss"])
        new[g] = s2
    pick = choose(new, r["best"], 0.3, local)
    if pick is None:
        continue
    s = sc[pick]
    tot["dev"] += 1
    tot["vloss"] += s["vloss"]
    tot["dE"] += s["E"] - sc[r["best"]]["E"]
    tot["hp<0.005"] += s["own_hp"] < 0.005
    tot["hp<0.02"] += s["own_hp"] < 0.02
    tot["vloss>=4"] += s["vloss"] >= 4.0
    if s["own_hp"] < 0.005:
        tot["vloss_lowhp"] += s["vloss"]
n = len(games)
print(
    f"M={M} L={L} floor={floor} games={n} replay(user settings)={replay_ok}/{replay_n} | per game: "
    f"dev {tot['dev']/n:.1f}  sum vloss {tot['vloss']/n:.1f}  sum dE {tot['dE']/n:+.1f}  "
    f"hp<0.5% {tot['hp<0.005']/n:.1f} (vloss {tot['vloss_lowhp']/n:.1f})  hp<2% {tot['hp<0.02']/n:.1f}  vloss>=4 {tot['vloss>=4']/n:.1f}"
)
