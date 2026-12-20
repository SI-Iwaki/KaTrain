"""実戦ログ（難解＋）から棋譜を復元する（KataGo 不要）。「劣勢の継続」（spec §10）の計測 extend_stock.py の入力を作る。

    python extend_logs_to_sgf.py --size 19 --min-moves 112 --out DIR LOG [LOG ...]

監視対局は、アプリの盤を取り込んだ時点の石が initialStones に入り、先に打つ色も入れ替わる。AI の色は手数の偶奇でなく、クエリの手順の
最後の色から決める。先読みのクエリ（priority が負）は架空の手を含むので使わない。ファイル名と AI の色（extend_stock.py に渡す形）を出す。
標準出力は ASCII のみ。
"""

import argparse
import json
import os
import re

QUERY = re.compile(r"^Sending query QUERY:\d+: (\{.*\})\s*$")
ap = argparse.ArgumentParser()
ap.add_argument("logs", nargs="+")
ap.add_argument("--size", type=int, default=19)
ap.add_argument("--min-moves", type=int, default=112)
ap.add_argument("--out", required=True)
a = ap.parse_args()
os.makedirs(a.out, exist_ok=True)
columns = "ABCDEFGHJKLMNOPQRST"[: a.size]


def point(gtp):
    return "" if gtp == "pass" else chr(97 + columns.index(gtp[0])) + chr(97 + a.size - int(gtp[1:]))


for path in a.logs:
    turns, cur = [], None
    for line in open(path, encoding="utf-8", errors="replace"):
        m = QUERY.match(line)
        if m:
            q = json.loads(m[1])
            if cur == {} and q["priority"] >= 1000 and q["analyzeTurns"] == [len(q["moves"])]:
                cur = {k: q[k] for k in ("moves", "komi", "initialStones", "initialPlayer")}
        elif line.startswith(f"Generating move using Enigma{a.size}PlusStrategy"):
            cur = {}
        elif cur is not None and line.startswith("Move generation complete: "):
            if cur:
                turns.append({**cur, "move": line.split()[3]})
            cur = None
    if not turns or len(turns[-1]["moves"]) + 1 < a.min_moves:
        continue
    to_play = [("W" if t["moves"][-1][0] == "B" else "B") if t["moves"] else t["initialPlayer"] for t in turns]
    ai, last = max("BW", key=to_play.count), turns[-1]
    moves = last["moves"] + [[ai, last["move"]]]
    broken = sum(moves[: len(t["moves"])] != t["moves"] for t in turns)  # 待った・打ち直しで本譜から外れた手番
    setup = "".join(f"A{c}" + "".join(f"[{point(g)}]" for k, g in last["initialStones"] if k == c) for c in "BW" if c in dict(last["initialStones"]))
    setup += f"PL[{last['initialPlayer']}]" if setup else ""
    name = os.path.join(a.out, os.path.basename(path)[:-4] + ".sgf")
    with open(name, "w", encoding="utf-8") as f:
        f.write(f"(;GM[1]FF[4]SZ[{a.size}]KM[{last['komi']}]RU[chinese]{setup}" + "".join(f";{c}[{point(g)}]" for c, g in moves) + ")")
    print(f"{name}:{ai}  moves {len(moves)}, off the main line {broken}")
