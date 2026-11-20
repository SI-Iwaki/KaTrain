# -*- coding: utf-8 -*-
"""inventory_cf.py の出力から「罠（E）をもっと買える手」の在庫と値段を出す（KataGo 不要・出力は ASCII）。

    python docs/superpowers/specs/calibration-data/enigma-fill/trap_inventory.py [--dir DIR]

実際に打った手より E（相手の期待損失）が MIN_DE 以上大きく、検証済みの損失がその手番の上限以内・着手後勝率が下限以上の手を
「買える罠」として数える。値段は 実際の手との損失の差（dvloss）。hp の床あり／なしの両方。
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

MIN_DE = 0.5


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=os.path.join(HERE, "recon"))
    args = ap.parse_args()
    turns = []
    for p in sorted(glob.glob(os.path.join(args.dir, "inv_game_*.json"))):
        ts = json.load(open(p, encoding="utf-8"))
        n_moves = max(t["depth"] for t in ts) if ts else 0
        for t in ts:
            t["label"] = LABELS.get(t["game"], "none")
            t["long"] = n_moves >= 88
            turns.append(t)

    def section(name, sel, floor):
        rows = [t for t in turns if sel(t)]
        games = len({t["game"] for t in rows})
        if not rows:
            return
        buys = []
        for t in rows:
            p = next((m for m in t["moves"] if m["gtp"] == t["played"]), None)
            if p is None:
                continue
            alts = [
                m
                for m in t["moves"]
                if m["gtp"] != t["played"] and m["vloss"] <= t["cap"] and m["wr_after"] >= t["min_wr"] and (m["own_hp"] or 0) >= floor and m["e"] - p["e"] >= MIN_DE
            ]
            if alts:
                a = max(alts, key=lambda m: (m["e"] - p["e"]) - max(0.0, m["vloss"] - p["vloss"]))  # 差引が最も良い罠
                buys.append((a["e"] - p["e"], a["vloss"] - p["vloss"], a["own_hp"] or 0))
        de = [b[0] for b in buys]
        dv = [b[1] for b in buys]
        pos = [b for b in buys if b[0] - max(0.0, b[1]) > 0]
        print(
            "%-34s hp>=%.2f: %3d turns/%2d games | buyable trap in %4.1f%% (%.1f/game) | dE mean %+.2f, dvloss mean %+.2f, median %+.2f | net-positive %d (%.1f/game) | hp median %.3f"
            % (name, floor, len(rows), games, 100 * len(buys) / len(rows), len(buys) / games, st.mean(de) if de else 0, st.mean(dv) if dv else 0, st.median(dv) if dv else 0, len(pos), len(pos) / games, st.median(b[2] for b in buys) if buys else 0)
        )

    for floor in (0.0, 0.03):
        section("all turns", lambda t: True, floor)
        section("close turns (cw=1)", lambda t: t["cw"] >= 1, floor)
        section("winning turns (cw<1)", lambda t: t["cw"] < 1, floor)
        section("simple 90+ games, close turns", lambda t: t["label"] == "simple" and t["long"] and t["cw"] >= 1, floor)
        section("simple 90+ games, winning turns", lambda t: t["label"] == "simple" and t["long"] and t["cw"] < 1, floor)
        section("good games, all turns", lambda t: t["label"] == "good", floor)
        print()
    # how often is the played move itself the top-E eligible move?
    top = n = 0
    for t in turns:
        p = next((m for m in t["moves"] if m["gtp"] == t["played"]), None)
        if p is None:
            continue
        el = [m for m in t["moves"] if m["vloss"] <= t["cap"] and m["wr_after"] >= t["min_wr"]]
        n += 1
        top += all(p["e"] >= m["e"] - 0.2 for m in el)
    print("played move is within 0.2 of the highest E among eligible probed moves: %.0f%% of %d turns" % (100 * top / n, n))


if __name__ == "__main__":
    main()
