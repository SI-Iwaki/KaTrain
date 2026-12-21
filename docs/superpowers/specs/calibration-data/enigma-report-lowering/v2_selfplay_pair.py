"""v2 Task 5: 13路 自己対局 A/B（改修前 OLD vs 最終版 NEW・同じ seed）を seed ごとに対にして集計する（KataGo 不要）。

使い方: python v2_selfplay_pair.py <OLD の dir> <NEW の dir> [--until 50]
前提: 両 dir に v2_selfplay_acc.py を先に走らせて v2_acc.json がある（本物の game_report の正確度）。
集計: 勝敗・終局リード（AI 視点）・相手の実損失/手（WATCH 木の opp mean_ptloss）・AI の top1/正確度・
劣勢（手数 < until の AI の手番で リード <= -x）に入った局と手番の割合・各経路の発火数（ログの行を数える）。
対の差は NEW - OLD の平均と seed 単位のブートストラップ 95% 区間。標準出力は ASCII のみ。
"""

import argparse
import json
import os
import random
import re
import statistics as st

ap = argparse.ArgumentParser()
ap.add_argument("old")
ap.add_argument("new")
ap.add_argument("--until", type=int, default=50)
ap.add_argument("--old-arm", default=None, help="OLD の実行ディレクトリのうちこのアームだけ（複数アームの実行用・省略で全部）")
ap.add_argument("--new-arm", default=None, help="NEW の実行ディレクトリのうちこのアームだけ")
args = ap.parse_args()

ROUTES = [
    "Underdog: played",
    "Deficit: played",
    "Deficit swap: played",
    "Surplus:",
    "Overdraft: played",
    "Gamble: played",
]


def load(d, only_arm=None):
    games = {}
    for ln in open(os.path.join(d, "games.jsonl"), encoding="utf-8"):
        r = json.loads(ln)
        if only_arm is None or r["arm"] == only_arm:
            games[r["seed"]] = r
    acc = json.load(open(os.path.join(d, "v2_acc.json"), encoding="utf-8"))
    leads = {}
    for ln in open(os.path.join(d, "moves.jsonl"), encoding="utf-8"):
        r = json.loads(ln)
        if (only_arm is not None and r.get("arm") != only_arm) or r.get("seed") not in games:
            continue
        if r.get("is_ai") and r["depth"] <= args.until and r.get("lead_before_ai") is not None:
            leads.setdefault(r["seed"], []).append(r["lead_before_ai"])
    out = {}
    for s, g in games.items():
        arm = g["arm"]
        w = g["reports"]["WATCH"]["all"]
        ls = leads.get(s, [])
        log = os.path.join(d, "logs", f"{arm}_{s}_{g['ai_color']}.log")
        text = open(log, encoding="utf-8", errors="replace").read() if os.path.exists(log) else ""
        out[s] = {
            "rank": g["rank"],
            "win": 1.0 if g["result"] == "win" else (0.5 if g["result"] in ("jigo", "draw") else 0.0),
            "final_lead": g["final_lead"],
            "n_moves": g["n_moves"],
            "opp_loss": w["opp"]["mean_ptloss"],
            "opp_top1": w["opp"]["top1"],
            "own_top1": acc[f"{arm}_{s}"][0],
            "own_acc": acc[f"{arm}_{s}"][1],
            "own_loss": w["ai"]["mean_ptloss"],
            "min_lead": min(ls) if ls else 0.0,
            "behind_turns": sum(x <= -1 for x in ls) / len(ls) if ls else 0.0,
            "n_ai_window": len(ls),
            **{r: len(re.findall(re.escape(r), text)) for r in ROUTES},
        }
    return out


def boot(xs, n=4000, seed=1):
    rnd = random.Random(seed)
    ms = sorted(st.mean(rnd.choice(xs) for _ in xs) for _ in range(n))
    return ms[int(0.025 * n)], ms[int(0.975 * n)]


A, B = load(args.old, args.old_arm), load(args.new, args.new_arm)
seeds = sorted(set(A) & set(B))
print("pairs: %d (old %d / new %d)" % (len(seeds), len(A), len(B)))
KEYS = [
    ("win", "win rate", 100),
    ("final_lead", "final lead (AI view)", 1),
    ("n_moves", "moves", 1),
    ("opp_loss", "opp mean ptloss/move", 1),
    ("opp_top1", "opp top1 %", 100),
    ("own_top1", "own top1 % (game_report)", 100),
    ("own_acc", "own accuracy (game_report)", 1),
    ("own_loss", "own mean ptloss/move", 1),
    ("min_lead", "min lead before move %d" % args.until, 1),
    ("behind_turns", "turns lead<=-1 before %d %%" % args.until, 100),
] + [(r, r.rstrip(":") + " /game", 1) for r in ROUTES]
print("%-34s %9s %9s %9s  %s" % ("metric", "OLD", "NEW", "NEW-OLD", "boot95 (pair by seed)"))
for k, name, sc in KEYS:
    a = [A[s][k] * sc for s in seeds]
    b = [B[s][k] * sc for s in seeds]
    dd = [y - x for x, y in zip(a, b)]
    lo, hi = boot(dd)
    print("%-34s %9.2f %9.2f %+9.2f  [%+.2f,%+.2f]" % (name, st.mean(a), st.mean(b), st.mean(dd), lo, hi))
for nm, X in (("OLD", A), ("NEW", B)):
    tot = {r: sum(X[s][r] for s in seeds) for r in ROUTES}
    beh = {x: sum(X[s]["min_lead"] <= -x for s in seeds) for x in (1, 3, 5)}
    res = {"win": sum(X[s]["win"] == 1 for s in seeds), "loss": sum(X[s]["win"] == 0 for s in seeds)}
    print(
        "%s: W-L %d-%d (jigo %d) | behind games <=-1 %d <=-3 %d <=-5 %d /%d | route totals %s"
        % (nm, res["win"], res["loss"], len(seeds) - res["win"] - res["loss"], beh[1], beh[3], beh[5], len(seeds), tot)
    )
print("per seed: seed rank | win O/N | final lead O/N | opp loss O/N | top1 O/N | acc O/N | min lead O/N")
for s in seeds:
    a, b = A[s], B[s]
    print(
        "  %d %-7s | %.1f %.1f | %+6.1f %+6.1f | %.2f %.2f | %4.1f %4.1f | %4.1f %4.1f | %+5.1f %+5.1f"
        % (
            s,
            a["rank"],
            a["win"],
            b["win"],
            a["final_lead"],
            b["final_lead"],
            a["opp_loss"],
            b["opp_loss"],
            a["own_top1"] * 100,
            b["own_top1"] * 100,
            a["own_acc"],
            b["own_acc"],
            a["min_lead"],
            b["min_lead"],
        )
    )
