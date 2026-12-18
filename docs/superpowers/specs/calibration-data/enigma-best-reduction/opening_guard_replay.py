"""序盤の自然な手への差し替えの歯止め（最善手の humanPolicy 70% 以上なら替えない・下限 10%）を、発動済みの 62 場面で選び直す確認（KataGo 起動あり）。

使い方: PYTHONIOENCODING=utf-8 PYTHONPATH=. python <このファイル>。ログの humanPolicy で分けた forced / low hp / keep と、今の選択の対応表を出す。
"""
import collections, glob, json, os, re, time
os.environ["KIVY_NO_ARGS"] = "1"
from katrain.core.ai import STRATEGY_REGISTRY
from katrain.core.constants import AI_ENIGMA_13_PLUS, DATA_FOLDER
from katrain.core.engine import KataGoEngine
from katrain.core.sgf_parser import Move
from katrain_debug.katrain_stub import KaTrainStub
from katrain_debug.runner import DebugGame, load_sgf_to_move
R = "experiments/selfplay/20261218_2148_natural-swap-13"
rx = re.compile(r"Natural: played (\S+) \(opening, vloss=([-\d.]+).*?own_hp=([\d.]+) vs best ([\d.]+).*?instead of (\S+)")
mv = collections.defaultdict(list)
for l in open(R + "/moves.jsonl", encoding="utf-8"):
    r = json.loads(l)
    if r["is_ai"]: mv[(r["arm"], r["seed"])].append(r)
pos = []
for f in sorted(glob.glob(R + "/logs/S10_*.log")):
    a, s, c = os.path.basename(f)[:-4].split("_")
    used = sorted(mv[(a, int(s))], key=lambda r: r["depth"])[:10]
    for m in rx.finditer(open(f, encoding="utf-8", errors="replace").read()):
        d = next(r["depth"] for r in used if r["move"] == m.group(1))
        pos.append((f"{R}/sgf/{a}_{s}_{c}.sgf", d - 1, m.group(5), m.group(1), float(m.group(3)), float(m.group(4))))
stub = KaTrainStub(os.path.expanduser(os.path.join(DATA_FOLDER, "config.json")), debug_level=1, quiet=True)
base = dict(stub.config(f"ai/{AI_ENIGMA_13_PLUS}") or {})
print("local natural settings", {k[13:]: v for k, v in base.items() if "natural" in k})
engine = KataGoEngine(stub, stub.config("engine"))
tab, times = collections.Counter(), []
try:
    for sgf, n, best, nat, hp, bhp in pos:
        node = load_sgf_to_move(sgf, n); root = node
        while root.parent: root = root.parent
        game = DebugGame(katrain=stub, engine=engine, move_tree=root); game.set_current_node(node); stub.game = game
        node.analyze(engine)
        while not node.analysis_complete:
            time.sleep(0.02); engine.check_alive(exception_if_dead=True)
        top = node.candidate_moves[0]["move"]
        del stub.logs[:]
        st = STRATEGY_REGISTRY[AI_ENIGMA_13_PLUS](game, {**base, "enigma13plus_opening_natural_loss": 1.0})
        t0 = time.time(); out = st._opening_natural_move(Move.from_gtp(top, player=node.next_player), node.next_player); times.append(time.time() - t0)
        msg = next((str(m) for m, _ in stub.logs if "Natural:" in str(m)), "")
        kind = "forced" if bhp >= .7 else "low hp" if hp < .1 else "keep"
        res = "guard" if "near-forced" in msg else "played" if out else "none"
        tab[(kind, res)] += 1
        if (kind, res) not in (("forced", "guard"), ("keep", "played")):
            print(f"{os.path.basename(sgf)[:-4]} m{n} was {best}->{nat} hp {hp} best {bhp} | top {top} | {msg.split('] ', 1)[-1][:170]}")
finally:
    engine.shutdown(finish=False)
for k, v in sorted(tab.items()): print(k, v)
print("time mean %.2f max %.2f" % (sum(times) / len(times), max(times)))
