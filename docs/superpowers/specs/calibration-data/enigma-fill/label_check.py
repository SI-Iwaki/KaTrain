# -*- coding: utf-8 -*-
"""ユーザーが実戦に付けた印（2026-11-20）と各指標の対応を見る（KataGo 不要・出力は ASCII）。

    python docs/superpowers/specs/calibration-data/enigma-fill/label_check.py

good = 「こういう碁がいい」/ mid = 「ふつう」/ simple = 「簡明すぎた」。AUC は good と simple の分離
（1.0 = good が全部上・0.5 = 無関係・0.0 = 逆）。向きは「大きいほど good」に揃えていない＝符号ごと読む。
"""
import json
import os
import statistics as st
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import build_compare_page as bc  # noqa: E402

LABELS = {
    "game_20261115_012916": "simple",
    "game_20261115_013918": "mid",
    "game_20261115_015204": "good",
    "game_20261116_003337": "simple",
    "game_20261116_011552": "good",
    "game_20261117_002354": "simple",
    "game_20261117_004136": "mid",
    "game_20261117_010136": "simple",
    "game_20261117_025051": "good",
    "game_20261117_070207": "simple",
    "game_20261118_011654": "mid",
    "game_20261118_020537": "simple",
    "game_20261119_144340": "simple",
    "game_20261119_150126": "simple",
    "game_20261119_152340": "simple",
    "game_20261119_171957": "simple",
}


def auc(pos, neg):
    if not pos or not neg:
        return float("nan")
    return sum((p > n) + 0.5 * (p == n) for p in pos for n in neg) / (len(pos) * len(neg))


def main():
    rows, _ = bc.compute(bc.load(os.path.join(HERE, "recon")))
    out = []
    for r in rows:
        if r["game"] not in LABELS:
            continue
        e = r["end"]
        out.append(
            dict(
                game=r["game"][5:],
                label=LABELS[r["game"]],
                moves=r["n_moves"],
                lead=r["final_lead"],
                end_empties=e["empties"],
                end_terr=e["ai_terr"] + e["opp_terr"],
                end_open=e["open"],
                stones=169 - e["empties"],
                caps_all=e["caps_by_ai"] + e["caps_by_opp"],
                dead_on_board=e["opp_dead"] + e["ai_dead"],
                killed=r["opp_damage"],
                lost=r["ai_damage"],
                terr_nk_x=r["terr_nk_x"],
                terr_nk8_x=r["terr_nk8_x"],
                unsettled_x=r["unsettled_x"],
                weak_x=r["weak_x"],
                opp_loss=r["opp_loss"],
            )
        )
    cols = [k for k in out[0] if k not in ("game", "label")]
    order = {"good": 0, "mid": 1, "simple": 2}
    print("%-16s %-6s " % ("game", "label") + " ".join("%11s" % c for c in cols))
    for r in sorted(out, key=lambda r: (order[r["label"]], -r["moves"])):
        print("%-16s %-6s " % (r["game"], r["label"]) + " ".join("%11s" % r[c] for c in cols))
    for name, sel in (("all labelled", out), ("90+ moves only", [r for r in out if r["moves"] >= 90])):
        g = [r for r in sel if r["label"] == "good"]
        s = [r for r in sel if r["label"] == "simple"]
        print("\nAUC good vs simple (%s: good %d, simple %d) and medians good / simple:" % (name, len(g), len(s)))
        for c in cols:
            print("  %-14s AUC %.2f   %8.1f / %8.1f" % (c, auc([r[c] for r in g], [r[c] for r in s]), st.median(r[c] for r in g), st.median(r[c] for r in s)))


if __name__ == "__main__":
    main()
