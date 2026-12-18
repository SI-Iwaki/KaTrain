"""最善手を打った手番のうち「罠の質を落とさずに替えられる余地」がどこに何手あるかを数える（KataGo 不要・上限見積もり）。

第1部（自己対局の A アーム・ログ＋棋譜の KT）: 最善手と一致した手番を 序盤委譲／プール空／net 比べ × 中盤／ヨセ に分け、
  visits>=10 で損が L 目以内・着手後勝率 30% 以上の別の手があった手番を数える（人間らしさは見ていない＝上限）。
第2部（実戦ログ・Score 行）: 中盤の net 比べで最善手が勝った手番のうち、最善手が罠になっていない（E < 0.5）もので、
  9段 humanPolicy >= 5%・検証済み損失が L 目以内の別の手があった手番を数える。
リポジトリのルートで実行: python free_stock.py <game_*.log> [...]
"""
import os
import re
import sys
from collections import Counter

os.environ["KIVY_NO_ARGS"] = "1"
HERE = os.path.dirname(os.path.abspath(__file__))
src = open(os.path.join(HERE, "pool_empty_why.py"), encoding="utf-8").read()
exec(src[: src.index("agree = Counter()")])

S = "experiments/selfplay/"
LIMS = (0.3, 0.5, 1.0, 2.0)
tot, hit, games, skipped = Counter(), Counter(), 0, 0
for d in (S + "20261217_2201_bestred-13", S + "20261217_2335_cap3-price-13"):
    for fn in sorted(os.listdir(os.path.join(d, "logs"))):
        if not fn.startswith("A_"):
            continue
        stem = fn[:-4]
        color = stem.rsplit("_", 1)[1]
        bl = blocks_of(os.path.join(d, "logs", fn))
        nodes = decision_nodes(os.path.join(d, "sgf", stem + ".sgf"), color)
        if len(bl) != len(nodes):
            skipped += 1
            continue
        games += 1
        for b, node in zip(bl, nodes):
            cands, lead, wr = candidates(node, color)
            if cands is None or node.children[0].move.gtp() != node.candidate_moves[0]["move"]:
                continue
            if b["kind"] == "opening":
                k = "1 opening handoff"
            elif b["kind"] != "pool":
                k = "4 other"
            else:
                k = ("2 pool empty" if b["adm"] == 0 else "3 best won net") + (" (yose)" if b.get("yose") else "")
            tot[k] += 1
            ok = [c["loss"] for c in cands if c["visits"] >= 10 and (c["wr"] is None or c["wr"] >= 0.3)]
            for L in LIMS:
                hit[(k, L)] += any(x <= L for x in ok)
print(f"[1] selfplay 13x13 arm A: games {games} (skipped {skipped}); matched turns per game, and those with another move within L points")
for k in sorted(tot):
    print(f"  {k:24s} matched {tot[k] / games:5.2f} | " + "  ".join(f"<={L}: {hit[(k, L)] / games:.2f}" for L in LIMS))
for L in LIMS:
    print(f"  all kinds <= {L}: {sum(hit[(k, L)] for k in tot) / games:.2f}")

score_re = re.compile(r"Score (\S+): vloss=(-?[\d.]+) .*? E=(-?[\d.]+) .*?find_hp=([\d.]+) own_hp=([\d.]+)")
res, ng = {}, Counter()
for path in sys.argv[1:]:
    block, size, seen = [], None, set()
    for ln in open(path, encoding="utf-8", errors="replace"):
        m = re.match(r"\[Enigma(\d+)Plus\w*\] (.*)", ln.rstrip("\n"))
        if not m:
            continue
        size, body = m.group(1), m.group(2)
        seen.add(size)
        if body.startswith("Waiting for regular analysis"):
            block = []
        block.append(body)
        if not body.startswith("Best move wins") or any("-> yose" in x for x in block):
            continue
        sc = [tuple([s.group(1)] + [float(s.group(i)) for i in range(2, 6)]) for s in map(score_re.match, block) if s]
        if not sc:
            continue
        r = res.setdefault(size, Counter())
        best, alts = sc[0], [a for a in sc[1:] if a[4] >= 0.05]
        r["best won net (mid)"] += 1
        weak = best[2] < 0.5
        r["  best is not a trap (E<0.5)"] += weak
        for L in (0.5, 1.0, 2.0):
            near = [a for a in alts if a[1] <= L]
            r[f"  natural alt (hp>=5%) within {L}"] += bool(near)
            r[f"  not a trap AND natural alt within {L}"] += weak and bool(near)
            r[f"  ... AND alt's E not lower, within {L}"] += weak and any(a[2] >= best[2] for a in near)
    for s in seen:
        ng[s] += 1
print("[2] real games")
for s in sorted(res, key=int):
    print(f"  {s}x{s}: games {ng[s]}")
    for k, v in res[s].items():
        print(f"    {k:44s} {v:4d}  /game {v / ng[s]:.2f}")
