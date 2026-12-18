"""難解＋の「プールが空（他の手がすべて損の上限か勝率の下限に引っかかった）」手番で、どちらの条件が効いていたかを数える（KataGo 不要）。

自己対局の戦略ログ（logs/<arm>_<seed>_<color>.log）の Pool 行から cap / min_wr / admissible を取り、
同じ局の棋譜（sgf/<arm>_<seed>_<color>.sgf）に KaTrain が保存した通常解析（KT）で、その手番の候補を
enigma9_admissible と同じ規則（最善手と pass 以外・visits>=1・relativePointsLost<=cap・打つ側の着手後勝率>=min_wr）で
数え直す。棋譜の解析が判断時と同じかは「全手番で admissible 数が一致するか」で検算する。
あわせて、全手番のリード（打つ側視点・目）と勝率（同）の対応表を出す。
使い方: python pool_empty_why.py <selfplay dir>:<arm>[,<arm>...] [...]
"""

import os
import re
import statistics as st
import sys
from collections import Counter, defaultdict

os.environ.setdefault("KIVY_NO_ARGS", "1")
os.environ.setdefault("KIVY_NO_CONSOLELOG", "1")
from katrain.core.game import KaTrainSGF  # noqa: E402

POOL_RE = re.compile(r"Pool: cap=([\d.]+) min_wr=(\d+)% admissible=(\d+)")


def blocks_of(log_path):
    """AI の手番ごとに (kind, cap, min_wr, admissible) を返す（序盤の 9段委譲は kind='opening'）。"""
    out, cur = [], None
    for ln in open(log_path, encoding="utf-8", errors="replace"):
        if "Strategy]" not in ln:
            continue
        if "Enigma" in ln and "Waiting for regular analysis" in ln:
            if cur is not None:
                out.append(cur)
            cur = {"kind": "other"}
            continue
        if cur is None:
            continue
        if "Opening handoff" in ln:
            cur["kind"] = "opening"
        m = POOL_RE.search(ln)
        if m:
            cur.update(kind="pool", cap=float(m.group(1)), min_wr=int(m.group(2)) / 100.0, adm=int(m.group(3)))
        if "-> yose" in ln:
            cur["yose"] = True
    if cur is not None:
        out.append(cur)
    return out


def decision_nodes(sgf_path, ai_color):
    root = KaTrainSGF.parse_file(sgf_path)
    nodes, node = [], root
    while node.children:
        child = node.children[0]
        if child.move and child.move.player == ai_color:
            nodes.append(node)
        node = child
    return nodes


def candidates(node, player):
    node.load_analysis()
    cm = node.candidate_moves
    if not cm:
        return None, None, None
    root = node.analysis["root"]
    sign = 1 if player == "B" else -1
    lead = sign * root["scoreLead"]
    wr = root["winrate"] if player == "B" else 1 - root["winrate"]
    best = cm[0]["move"]
    out = []
    for d in cm:
        if d.get("visits", 0) < 1 or d["move"] in (best, "pass"):
            continue
        w = d.get("winrate")
        out.append(
            {
                "gtp": d["move"],
                "loss": d["relativePointsLost"],
                "visits": d["visits"],
                "wr": None if w is None else (w if player == "B" else 1 - w),
            }
        )
    return out, lead, wr


agree = Counter()
why = Counter()
cheapest = []
lead_wr = []
n_games = 0
for spec in sys.argv[1:]:
    d, arms = spec.rsplit(":", 1)
    for arm in arms.split(","):
        for fn in sorted(os.listdir(os.path.join(d, "logs"))):
            if not fn.startswith(arm + "_"):
                continue
            stem = fn[:-4]
            color = stem.rsplit("_", 1)[1]
            bl = blocks_of(os.path.join(d, "logs", fn))
            nodes = decision_nodes(os.path.join(d, "sgf", stem + ".sgf"), color)
            if len(bl) != len(nodes):
                agree["game skipped (turn count mismatch)"] += 1
                continue
            n_games += 1
            for b, node in zip(bl, nodes):
                cands, lead, wr = candidates(node, color)
                if cands is None:
                    continue
                lead_wr.append((lead, wr))
                if b["kind"] != "pool":
                    continue
                cap, mw = b["cap"], b["min_wr"]
                adm = [c for c in cands if c["loss"] <= cap and (c["wr"] is None or c["wr"] >= mw)]
                agree["same" if (len(adm) == 0) == (b["adm"] == 0) else "differ"] += 1
                if b["adm"] != 0:
                    continue
                why["pool empty turns"] += 1
                if b.get("yose"):
                    why["  in yose"] += 1
                if not cands:
                    why["  no other move searched"] += 1
                    continue
                cap_ok = [c for c in cands if c["loss"] <= cap]
                wr_ok = [c for c in cands if c["wr"] is None or c["wr"] >= mw]
                if not cap_ok and not wr_ok:
                    why["  every move fails both"] += 1
                elif not cap_ok:
                    why["  loss cap alone blocks (some move passes wr)"] += 1
                elif not wr_ok:
                    why["  winrate floor alone blocks (some move passes cap)"] += 1
                else:
                    why["  mixed (each move fails one)"] += 1
                c0 = min(cands, key=lambda c: c["loss"])
                cheapest.append((c0["loss"], cap, lead, wr, c0["wr"], c0["visits"]))

print(f"games {n_games}; analysis check (admissible==0 agrees with log): {dict(agree)}")
for k, v in why.items():
    print(f"{k:52s} {v:4d}  /game {v / max(1, n_games):.2f}")
if cheapest:
    over = [l - c for l, c, *_ in cheapest]
    print(
        "cheapest alternative: loss over cap  median %.2f  p25 %.2f  p75 %.2f"
        % (st.median(over), *[sorted(over)[int(len(over) * q)] for q in (0.25, 0.75)])
    )
    for lo, hi in ((0, 0.5), (0.5, 1), (1, 2), (2, 4), (4, 99)):
        n = sum(lo <= o < hi for o in over)
        print(f"  over cap by {lo}-{hi}: {n} ({n / len(over):.0%})")
    print(
        "root lead at pool-empty turns: median %.1f  wr median %.0f%%"
        % (st.median(c[2] for c in cheapest), 100 * st.median(c[3] for c in cheapest))
    )
    lowwr = sum(1 for c in cheapest if c[3] < 0.7)
    print(f"  of which root wr < 70%: {lowwr}")

print("lead (mover's view) -> winrate (mover's view), all AI turns")
bins = defaultdict(list)
for lead, wr in lead_wr:
    b = max(-6, min(10, int(lead // 1)))
    bins[b].append(wr)
for b in sorted(bins):
    xs = bins[b]
    print(
        f"  lead {b:+d}..{b + 1:+d}: n={len(xs):4d}  wr median {100 * st.median(xs):5.1f}%  p10 {100 * sorted(xs)[len(xs) // 10]:5.1f}%"
    )
