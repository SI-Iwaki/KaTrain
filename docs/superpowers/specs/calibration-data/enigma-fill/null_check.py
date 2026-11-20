# -*- coding: utf-8 -*-
"""在庫の数字が測定誤差だけで出る水準かを確かめる（KataGo 不要・出力は ASCII）。

    python docs/superpowers/specs/calibration-data/enigma-fill/null_check.py [--hp-floor 0.03]

同じ局面を 2 回測った差（inventory_cf の「打った手の子局面」と ownership_trace の同じ局面・どちらも 500v）の分布を誤差とみなし、
各手番で「資格のある別の手の数」だけその分布から引いて最大の改善を取る＝別の手が全部打った手と同じ中身だった場合の帰無分布。
観測（別の手の中の最大の改善）がしきい値以上の手番の割合を、帰無（200 回の平均）と並べる。
"""
import argparse
import glob
import json
import os
import random
import statistics as st

HERE = os.path.dirname(os.path.abspath(__file__))
# (名前, 候補の値, トレースの値, 向き, しきい値)
FEATS = [
    ("terr (settled territory, lower)", lambda m: m["ai_terr"] + m["opp_terr"], lambda t: t["ai_terr"] + t["opp_terr"], -1, (2, 4, 6, 8, 10)),
    ("opp_weak (opponent weak stones, higher)", lambda m: m["opp_weak"], lambda t: t["opp_weak"], +1, (2, 3, 5, 8)),
    ("weak both (higher)", lambda m: m["opp_weak"] + m["ai_weak"], lambda t: t["opp_weak"] + t["ai_weak"], +1, (3, 5, 8)),
    ("unsettled (higher)", lambda m: m["unsettled"], lambda t: t["unsettled"], +1, (5, 10, 20, 30)),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=os.path.join(HERE, "recon"))
    ap.add_argument("--hp-floor", type=float, default=0.03)
    ap.add_argument("--free", action="store_true", help="損も罠も失わない別の手だけ（dvloss <= 0.3・dE >= -0.2）")
    args = ap.parse_args()
    rng = random.Random(1)
    turns = []
    for p in sorted(glob.glob(os.path.join(args.dir, "inv_game_*.json"))):
        ts = json.load(open(p, encoding="utf-8"))
        if not ts:
            continue
        tr = {r["depth"]: r for r in json.load(open(os.path.join(args.dir, "trace_" + ts[0]["game"] + ".json"), encoding="utf-8"))["rows"]}
        for t in ts:
            pm = next((m for m in t["moves"] if m["gtp"] == t["played"]), None)
            if pm is None:
                continue
            alts = [m for m in t["moves"] if m["gtp"] != t["played"] and m["vloss"] <= t["cap"] and m["wr_after"] >= t["min_wr"] and (m["own_hp"] or 0) >= args.hp_floor]
            if args.free:
                alts = [m for m in alts if m["vloss"] - pm["vloss"] <= 0.3 and m["e"] - pm["e"] >= -0.2]
            turns.append((pm, alts, tr.get(t["depth"] + 1)))
    n = len(turns)
    print("turns %d, hp floor %.2f%s, mean eligible alternatives %.2f" % (n, args.hp_floor, " (free only)" if args.free else "", st.mean(len(a) for _, a, _ in turns)))
    for name, fm, ft, sgn, ths in FEATS:
        noise = [sgn * (fm(pm) - ft(t)) for pm, _, t in turns if t]
        obs = [max((sgn * (fm(m) - fm(pm)) for m in alts), default=None) for pm, alts, _ in turns]
        reps = 200
        null_counts = {th: 0 for th in ths}
        for _ in range(reps):
            for _, alts, _t in turns:
                if not alts:
                    continue
                best = max(rng.choice(noise) for _ in alts)
                for th in ths:
                    null_counts[th] += best >= th
        print("\n%s: re-measurement sd %.1f" % (name, st.pstdev(noise)))
        for th in ths:
            o = sum(1 for v in obs if v is not None and v >= th)
            e = null_counts[th] / reps
            print("   best alternative better by >= %2d: observed %5.1f%% of turns (%.1f/game) | noise alone %5.1f%% | excess %+5.1f%% (%+.1f/game)" % (th, 100 * o / n, o / 20, 100 * e / n, 100 * (o - e) / n, (o - e) / 20))


if __name__ == "__main__":
    main()
