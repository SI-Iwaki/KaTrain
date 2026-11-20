# -*- coding: utf-8 -*-
"""inventory_cf.py の出力を集計する（KataGo 不要・出力は ASCII）。

    python docs/superpowers/specs/calibration-data/enigma-fill/inventory_report.py [--dir DIR] [--hp-floor 0.03]

実際に打った手（＝難解＋の選択）を基準に、同じ手番の「資格のある別の手」（検証済みの損失 <= その手番の上限・
着手後勝率 >= 下限・9 段の humanPolicy >= 床）の中に、狙いに合う手がどれだけあったかを数える。
  opp_unst … 相手の不安定な石群の石数（多いほど、相手の大石を攻めている）
  terr     … 両者の確定した地（少ないほど、地が固まっていない）
  unsettled… 未確定の点（多いほど）
値段は 実際の手との差: dvloss（損失・目）と dE（相手の期待損失＝罠の大きさ・目）。
「ただ」＝ dvloss <= 0.3 かつ dE >= -0.2（損も罠も失わない）。
印（good / mid / simple）は label_check.LABELS。
"""

import argparse
import glob
import json
import os
import statistics as st
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from label_check import LABELS  # noqa: E402

# (key, 向き +1 = 大きいほど狙いに合う, しきい値)
TARGETS = [("opp_unst", +1, (3, 6)), ("terr", -1, (2, 4)), ("unsettled", +1, (5, 10))]
FREE_DVLOSS = 0.3
FREE_DE = -0.2


def load(dir_):
    turns = []
    for p in sorted(glob.glob(os.path.join(dir_, "inv_game_*.json"))):
        for r in json.load(open(p, encoding="utf-8")):
            for m in r["moves"]:
                m["terr"] = m["ai_terr"] + m["opp_terr"]
            r["label"] = LABELS.get(r["game"], "none")
            turns.append(r)
    return turns


def mean(v):
    v = list(v)
    return st.mean(v) if v else float("nan")


def corr(a, b):
    if len(a) < 3:
        return None
    ma, mb = st.mean(a), st.mean(b)
    sa = sum((x - ma) ** 2 for x in a) ** 0.5
    sb = sum((x - mb) ** 2 for x in b) ** 0.5
    return sum((x - ma) * (y - mb) for x, y in zip(a, b)) / (sa * sb) if sa and sb else None


def analyse(turns, hp_floor):
    """turn ごとに 基準手 p と 資格のある別の手の一覧を付ける。"""
    out = []
    for r in turns:
        p = next((m for m in r["moves"] if m["gtp"] == r["played"]), None)
        if p is None:
            continue
        alts = [
            m
            for m in r["moves"]
            if m["gtp"] != r["played"]
            and m["vloss"] <= r["cap"]
            and m["wr_after"] >= r["min_wr"]
            and (m["own_hp"] or 0) >= hp_floor
        ]
        out.append(dict(r=r, p=p, alts=alts))
    return out


def section(name, rows):
    n = len(rows)
    if not n:
        return
    games = len({x["r"]["game"] for x in rows})
    with_alt = [x for x in rows if x["alts"]]
    print("\n== %s: %d turns in %d games (%.1f turns/game) ==" % (name, n, games, n / games))
    print(
        "  played move: vloss %.2f  E %.2f  own_hp %.2f  | played == KataGo best %.0f%%"
        % (
            mean(x["p"]["vloss"] for x in rows),
            mean(x["p"]["e"] for x in rows),
            mean(x["p"]["own_hp"] or 0 for x in rows),
            100 * mean(x["p"]["gtp"] == x["r"]["best"] for x in rows),
        )
    )
    print(
        "  turns with >=1 eligible alternative: %.0f%%  (median %d alternatives)"
        % (100 * len(with_alt) / n, st.median(len(x["alts"]) for x in rows))
    )
    for key, sgn, ths in TARGETS:
        spread, deltas = [], []
        for x in with_alt:
            vals = [m[key] for m in x["alts"]] + [x["p"][key]]
            spread.append(max(vals) - min(vals))
            best = max(x["alts"], key=lambda m: sgn * m[key])
            deltas.append(sgn * (best[key] - x["p"][key]))
        print(
            "  [%s] range among eligible moves: median %.0f  | best alternative vs played: median %+.0f, mean %+.1f"
            % (key, st.median(spread), st.median(deltas), mean(deltas))
        )
        for th in ths:
            anyp, free = [], []
            for x in rows:
                good = [m for m in x["alts"] if sgn * (m[key] - x["p"][key]) >= th]
                if good:
                    a = min(good, key=lambda m: m["vloss"] - x["p"]["vloss"])  # 最も安い
                    anyp.append((a["vloss"] - x["p"]["vloss"], a["e"] - x["p"]["e"]))
                    fr = [
                        m
                        for m in good
                        if m["vloss"] - x["p"]["vloss"] <= FREE_DVLOSS and m["e"] - x["p"]["e"] >= FREE_DE
                    ]
                    if fr:
                        free.append(1)
            print(
                "      improve by >= %d: %.0f%% of turns (%.1f/game; cheapest costs dvloss %+.2f, dE %+.2f on average) | free: %.0f%% (%.1f/game)"
                % (
                    th,
                    100 * len(anyp) / n,
                    len(anyp) / games,
                    mean(a for a, _ in anyp),
                    mean(b for _, b in anyp),
                    100 * len(free) / n,
                    len(free) / games,
                )
            )
    # within-turn correlation between E and the features (do traps and the preference agree?)
    for key, sgn, _ in TARGETS:
        cs = []
        for x in rows:
            ms = x["alts"] + [x["p"]]
            c = corr([m["e"] for m in ms], [sgn * m[key] for m in ms])
            if c is not None:
                cs.append(c)
        if cs:
            print(
                "  within-turn corr(E, %s%s): median %+.2f (n=%d turns)"
                % ("" if sgn > 0 else "-", key, st.median(cs), len(cs))
            )
    # captures
    cap_turns = [x for x in rows if x["p"]["caught"] >= 3]
    avoid = [x for x in cap_turns if any(m["caught"] == 0 and m["vloss"] - x["p"]["vloss"] <= 0.5 for m in x["alts"])]
    print(
        "  played move captured >= 3 stones: %d turns (%.2f/game); a non-capturing eligible move within +0.5 loss existed in %d"
        % (len(cap_turns), len(cap_turns) / games, len(avoid))
    )
    # sacrifice (furikawari-like): own dead stones +3 or more than played, loss within +0.5
    sac = [
        x
        for x in rows
        if any(m["ai_dead"] - x["p"]["ai_dead"] >= 3 and m["vloss"] - x["p"]["vloss"] <= 0.5 for m in x["alts"])
    ]
    print(
        "  eligible move that gives up >= 3 more own stones within +0.5 loss: %d turns (%.2f/game)"
        % (len(sac), len(sac) / games)
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=os.path.join(HERE, "recon"))
    ap.add_argument("--hp-floor", type=float, default=0.03)
    args = ap.parse_args()
    turns = load(args.dir)
    rows = analyse(turns, args.hp_floor)
    print("turns loaded: %d (with the played move probed: %d); hp floor %.2f" % (len(turns), len(rows), args.hp_floor))
    section("all games", rows)
    for lab in ("good", "mid", "simple"):
        section("label " + lab, [x for x in rows if x["r"]["label"] == lab])
    long_simple = [
        x
        for x in rows
        if x["r"]["label"] == "simple" and max(t["depth"] for t in turns if t["game"] == x["r"]["game"]) >= 88
    ]
    section("label simple, 90+ move games", long_simple)
    section("close (cost weight 1)", [x for x in rows if x["r"]["cw"] >= 1])
    section("winning (spending mode)", [x for x in rows if x["r"]["cw"] < 1])
    section("moves 10-49", [x for x in rows if x["r"]["depth"] < 50])
    section("moves 50-89", [x for x in rows if 50 <= x["r"]["depth"] < 90])


if __name__ == "__main__":
    main()
