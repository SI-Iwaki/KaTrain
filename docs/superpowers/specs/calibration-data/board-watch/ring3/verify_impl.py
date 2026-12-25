"""本体の判定（move_difficulty.ring_difficulty_of・本物の GameNode）が、計測した規則と同じ色を返すか。19路は R1、同じ値を 9路用の判定に通すと R0"""
import collections, json
from color19 import D, load, rule
from katrain.core.game_node import GameNode
from katrain.core.move_difficulty import classify_ring_difficulty, format_ring_difficulty, ring_difficulty_of
from katrain.core.sgf_parser import Move
import katrain.core.move_difficulty as md
N = {"hard": "hard", "obvious": "obv", "normal": "norm"}; R = [json.loads(l) for l in open(D / "reread19.jsonl")]; X = load(); c = collections.Counter(); ex = {}
for r, x in zip(R, X):
    pl = "BW"[r["ai"]]; p = GameNode(properties={"SZ": ["19"], "PL": [pl]}); base = {m["move"]: dict(m, pointsLost=0.0, winrate=0.5) for m in r["mi"]}
    p.analysis = {"moves": base, "root": {"scoreLead": r["lead"], "winrate": 0.5, "visits": 2500}, "completed": True}; p.ring_human_policy = r["hp"]
    assert p.next_player == pl and tuple(p.board_size) == (19, 19)
    n = p.play(Move.from_gtp(x["act"], player=pl)); logs = []; k, info = ring_difficulty_of(n, log=logs.append)
    c["19 same as R1"] += N[k] == rule("R1", x); c["n"] += 1; ex.setdefault(k, logs[0])
    old, md.RING_TEMPO_SIZES = md.RING_TEMPO_SIZES, (); k0, _ = classify_ring_difficulty(list(base.values()), p.candidate_moves, r["hp"], x["act"], pl, (19, 19)); md.RING_TEMPO_SIZES = old
    c["old rule same as R0"] += N[k0] == rule("R0", x); c["19 " + N[k]] += 1
print(dict(c))
for v in ex.values(): print(v)
