"""自己対局の戦略ログから「最善手の差し替え」が働いた手番を抜き出し、deficit_swap_branch.py の入力（STOCK.json）にする（KataGo 不要）。

    PYTHONPATH=. python deficit_swap_from_logs.py --out STOCK.json RUN_DIR [RUN_DIR ...]

RUN_DIR は experiments/selfplay/<日時>_<label>。手数は moves.jsonl の「打った手・直前のリード」で引く。標準出力は ASCII のみ。
"""
import argparse
import collections
import glob
import json
import os
import re

LINE = re.compile(
    r"Deficit swap: played (\S+) \(lead (\S+) -> (\S+), vloss=(\S+), E=(\S+) vs best (\S+), find_hp=(\S+) vs (\S+), "
    r"own_hp=(\S+) vs (\S+)\) instead of (\S+)"
)
ap = argparse.ArgumentParser()
ap.add_argument("dirs", nargs="+")
ap.add_argument("--out", required=True)
a = ap.parse_args()
rows, missed, games = [], 0, 0
for d in a.dirs:
    moves = collections.defaultdict(list)
    for line in open(os.path.join(d, "moves.jsonl"), encoding="utf-8"):
        m = json.loads(line)
        if m["is_ai"]:
            moves[f"{m['arm']}_{m['seed']}_{m['player']}"].append(m)
    for path in sorted(glob.glob(os.path.join(d, "logs", "*.log"))):
        game, last = os.path.basename(path)[:-4], 0
        games += 1
        for g in LINE.finditer(open(path, encoding="utf-8", errors="ignore").read()):
            lead, after, vloss, e, best_e, find, best_find, hp, best_hp = map(float, g.groups()[1:-1])
            turn = next((m for m in moves[game] if m["depth"] > last and m["move"] == g[1] and m["best_at_decision"] == g[11]), None)
            if turn is None:
                missed += 1
                continue
            last = turn["depth"]
            rows.append({
                # depth は「打つ前の手数」（load_sgf_to_move に渡す値）
                "game": game, "sgf_dir": os.path.join(d, "sgf"), "depth": turn["depth"] - 1, "lead": lead, "best": g[11], "move": g[1],
                "kind": "swap", "forced": None,
                "entries": [
                    {"gtp": g[11], "loss": 0.0, "lead": lead, "own_hp": best_hp, "e": best_e, "find": best_find},
                    {"gtp": g[1], "loss": vloss, "lead": after, "own_hp": hp, "e": e, "find": find},
                ],
            })
json.dump(rows, open(a.out, "w", encoding="utf-8"), indent=1)
print(f"{games} games, {len(rows)} swap turns, {missed} not matched; sgf dirs: {','.join(sorted({r['sgf_dir'] for r in rows}))}")
