"""大差時の損の上限 large_lead_max_loss を上げたとき、中盤のプールが空の手番のうち何手番でプールに手が入るかの上限見積もり（KataGo 不要）。

pool_empty_why.py の関数を使う（ログ＋棋譜の KT）。プールに入っても net 比べ・ΔE 床・自然さの床で落ちうるので上限。
リポジトリのルートで実行する。
"""
import os, sys, re, collections
os.environ["KIVY_NO_ARGS"] = "1"
src = open(r"docs/superpowers/specs/calibration-data/enigma-best-reduction/pool_empty_why.py", encoding="utf-8").read()
src = src[: src.index("agree = Counter()")]
exec(src)
S = "experiments/selfplay/"
runs = [(S + "20261217_2201_bestred-13", ["A", "N", "P"]), (S + "20261217_2335_cap3-price-13", ["A"])]
TARGET, MAXLOSS, MINWR = 2.0, 1.5, 0.30
res = collections.Counter(); games = 0
for d, arms in runs:
    for arm in arms:
        for fn in sorted(os.listdir(os.path.join(d, "logs"))):
            if not fn.startswith(arm + "_"): continue
            stem = fn[:-4]; color = stem.rsplit("_", 1)[1]
            bl = blocks_of(os.path.join(d, "logs", fn))
            nodes = decision_nodes(os.path.join(d, "sgf", stem + ".sgf"), color)
            if len(bl) != len(nodes): continue
            games += 1
            for b, node in zip(bl, nodes):
                if b["kind"] != "pool" or b["adm"] != 0 or b.get("yose"): continue
                cands, lead, wr = candidates(node, color)
                if cands is None: continue
                band = "lead>=15" if lead >= 15 else ("lead 3.5-15" if lead > TARGET + MAXLOSS else "close (lead<=3.5)")
                res[(band, "turns")] += 1
                for L in (10, 12, 15):
                    cap = max(MAXLOSS, min(L, lead - TARGET)) if lead > TARGET + MAXLOSS else MAXLOSS
                    if any(c["loss"] <= cap and (c["wr"] is None or c["wr"] >= MINWR) for c in cands):
                        res[(band, f"unlocked at large_cap {L}")] += 1
print("games", games, "(mid-game pool-empty turns only; upper bound = some move enters the pool)")
for k in sorted(res):
    print(f"  {k[0]:18s} {k[1]:24s} {res[k]:4d}  /game {res[k]/games:.2f}")
