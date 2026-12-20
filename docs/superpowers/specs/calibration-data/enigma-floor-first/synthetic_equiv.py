"""合成局面で、床の判定を「読んだ後」に行う旧版 ai.py と「読む前」に行う新版の選ぶ手を突き合わせる（KataGo 不要）。

使い方: python synthetic_equiv.py <旧版 ai.py> [回数]   （リポジトリのルートで実行）
"""
import importlib.util
import os
import random
import sys
import types
from collections import Counter

os.environ["KIVY_NO_ARGS"] = "1"
sys.path.insert(0, os.getcwd())
import katrain.core.ai as new  # noqa: E402
from katrain.core.sgf_parser import Move  # noqa: E402

spec = importlib.util.spec_from_file_location("old_ai", sys.argv[1])
old = importlib.util.module_from_spec(spec)
spec.loader.exec_module(old)
N = int(sys.argv[2]) if len(sys.argv) > 2 else 20000
CLASSES = [("Enigma9Strategy", 9), ("Enigma9PlusStrategy", 9), ("Enigma13Strategy", 13), ("Enigma13PlusStrategy", 13),
           ("Enigma19Strategy", 19), ("Enigma19PlusStrategy", 19)]


def rnd_hp(r, size, gtps):
    arr = [0.0] * (size * size + 1)
    for g in gtps:
        x, y = Move.from_gtp(g).coords
        arr[(size - 1 - y) * size + x] = r.choice([0.0, 0.0005, 0.002, 0.005, 0.0099, 0.01, 0.02, 0.05, 0.1, 0.3, 0.7, 0.9])
    return arr


def case(seed):
    r = random.Random(seed)
    cls, size = r.choice(CLASSES)
    points = [Move((x, y)).gtp() for x in range(size) for y in range(size)]
    r.shuffle(points)
    moves, replies = points[: r.randint(1, 40)], points[40:60]
    lead = r.choice([-6, -2, -0.5, 0.5, 2, 4, 8, 15, 30]) + r.random()
    cands, raw = [], 0.0
    for i, g in enumerate(moves):
        cands.append({"move": g, "pointsLost": raw, "relativePointsLost": raw, "visits": r.choice([1, 2, 12, 80, 500]),
                      "winrate": r.random()})
        raw += r.random() * r.choice([0.05, 0.3, 1.0])
    if r.random() < 0.9:
        cands.append({"move": "pass", "pointsLost": 30.0, "relativePointsLost": 30.0, "visits": 5, "winrate": 0.1})
    child = {}
    for c in cands:
        g = c["move"]
        sign = -1  # 子局面の手番は白＝黒視点の scoreLead を白番の候補に付ける
        infos, l0 = [], lead - c["pointsLost"] + r.gauss(0, 0.6)
        for j, rep in enumerate(r.sample(replies, r.randint(1, 8))):
            infos.append({"move": rep, "order": j, "visits": r.choice([1, 12, 60, 300]),
                          "scoreLead": l0 - sign * j * r.random() * 3, "winrate": r.random(), "prior": 0.1})
        clean = {"moveInfos": infos, "rootInfo": {"scoreLead": l0, "winrate": min(0.99, max(0.01, 0.5 + l0 / 20))}}
        hp = {"humanPolicy": rnd_hp(r, size, [i["move"] for i in infos])}
        child[g] = {"clean": clean if r.random() > 0.01 else None, "hp": hp if r.random() > 0.01 else None}
    parent = {"humanPolicy": rnd_hp(r, size, moves)} if r.random() > 0.01 else None
    p = getattr(new, cls).KEY_PREFIX
    st = {
        f"{p}_min_own_hp": r.choice([0.0, 0.002, 0.005, 0.01, 0.02, 0.05]), f"{p}_max_loss": r.choice([1.5, 4.0, 10.0]),
        f"{p}_large_lead_max_loss": r.choice([8.0, 14.0]), f"{p}_min_winrate": r.choice([0.0, 0.25, 0.4]),
        f"{p}_net_margin": r.choice([0.0, 0.3]), f"{p}_opening_humanstyle_moves": 0,
        f"{p}_locality_stddev": r.choice([0.0, 1.0, 5.0]), f"{p}_locality_slack": r.choice([0.0, 0.4]),
        f"{p}_aim_jigo": r.random() < 0.1, f"{p}_gamble_until_move": r.choice([0, 50]),
        f"{p}_underdog_until_move": r.choice([0, 100]), f"{p}_underdog_deficit": 3.0, f"{p}_underdog_probes": 12,
        f"{p}_overdraft_deficit": r.choice([0.0, 2.5]), f"{p}_overdraft_answered_max": r.choice([0.0, 99.0]),
    }
    if "Plus" in cls:
        st.update({f"{p}_probe_extra": r.choice([0, 4, 6]), f"{p}_near_margin": r.choice([0.0, 0.5]),
                   f"{p}_close_cost_weight": r.choice([1.0, 0.5]), f"{p}_mid_natural_loss": r.choice([0.0, 1.0]),
                   f"{p}_yose_natural_loss": r.choice([0.0, 1.0]), f"{p}_winning_natural_lead": r.choice([0.0, 10.0]),
                   f"{p}_winning_natural_loss": 2.0, f"{p}_natural_min_hp": r.choice([0.02, 0.1])})
        if size > 9:
            st[f"{p}_opening_deficit_until_move"] = r.choice([0, 110])
    return cls, size, cands, lead, child, parent, st, r.choice([20, 45, 80, 130, 200]), r.random() < 0.3


def run(mod, c):
    cls, size, cands, lead, child, parent, st, depth, endgame = c
    logs, probed = [], []
    node = types.SimpleNamespace(next_player="B", player="W", depth=depth, move=None, analysis_complete=True,
                                 analysis={"root": {"scoreLead": lead}}, candidate_moves=cands, policy_ranking=[])
    game = types.SimpleNamespace(katrain=types.SimpleNamespace(log=lambda m, *a, **k: logs.append(str(m))),
                                 current_node=node, board_size=(size, size), root=types.SimpleNamespace(placements=[]))
    klass = getattr(mod, cls)
    if endgame:
        setattr(game, f"_{klass.KEY_PREFIX}_endgame", True)
    s = klass(game, dict(st))

    def probe(gtps, player, parent_hp=False):
        probed.extend(gtps)
        return {g: child.get(g, {"clean": None, "hp": None}) for g in gtps}, parent if parent_hp else None

    def query(label, **kw):
        if label == "Probe":
            return {"ownership": [0.0] * (size * size), "rootInfo": {"scoreLead": lead}}
        return parent

    s._probe_children, s._run_query = probe, query
    ponder = []
    s._start_ponder = lambda g, pr, pl: ponder.append((g, pr is not None))
    move, thoughts = s.generate_move()
    # 比べないログ: 時間・床で落とした行・床で落ちる候補の子局面が（わざと混ぜた）失敗だった行・unprobed の一覧
    skip = ("着手決定に", "own hp", "Natural: none", "Probe incomplete")
    keep = [m for m in logs if not any(w in m for w in skip)]
    return (move.gtp(), thoughts, s.ring_decision, ponder, keep, vars(game).get(f"_{klass.KEY_PREFIX}_endgame")), probed


bad, moves_bad, saved, total, kinds = 0, 0, 0, 0, Counter()
for seed in range(N):
    c = case(seed)
    (a, pa), (b, pb) = run(old, c), run(new, c)
    kinds[a[2]["kind"]] += 1
    total += len(pa)
    saved += len(pa) - len(pb)
    moves_bad += a[:4] != b[:4] or a[5] != b[5]  # 手・理由の文・罠の判定・先読みの相手・ヨセの判定
    if a != b:
        bad += 1
        if bad <= 5:
            print("DIFF seed", seed, a[0], b[0], a[2], b[2])
            for x, y in zip(a[4], b[4]):
                if x != y:
                    print("  old", x.encode("ascii", "replace").decode()[:200], "\n  new", y.encode("ascii", "replace").decode()[:200])
                    break
print(f"cases {N} decision differs {moves_bad} / any log line differs {bad} | child probes {total} -> {total - saved} | kinds {dict(kinds)}")
