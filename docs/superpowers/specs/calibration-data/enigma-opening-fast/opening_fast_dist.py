"""序盤の 1 手の確率分布が、探索数を減らすとどれだけ変わるか（抽選をせずに分布で比べる）。時間は測らない。"""
import os, sys, glob, time, json, collections
os.environ["KIVY_NO_ARGS"] = "1"; sys.path.insert(0, os.getcwd())
from katrain.core.ai import Enigma19PlusStrategy
from katrain.core.engine import KataGoEngine
from katrain.core.sgf_parser import Move
from katrain_debug.katrain_stub import KaTrainStub
from katrain_debug.runner import DebugGame, load_sgf_to_move
V = {"full": (2500, 2500, 500), "full2": (2500, 2500, 500), "full3": (2500, 2500, 500), "R200": (200, 2500, 500), "S200": (2500, 200, 500),
     "S500": (2500, 500, 500), "C150": (2500, 2500, 150), "f200": (200, 200, 150), "f400": (400, 400, 300), "P150": (200, "probe", 150), "P100": (200, "probe", 100)}
stub = KaTrainStub(os.path.expanduser("~/.katrain/config.json"), debug_level=0, quiet=True)
engine = KataGoEngine(stub, stub.config("engine")); settings = stub.config("ai/ai:enigma19plus")
orig = engine.request_analysis; cur = {"c": 500}
def patched(node, *a, **k):
    if k.get("visits") == 500: k["visits"] = cur["c"]
    return orig(node, *a, **k)
engine.request_analysis = patched
def wait(fn):
    while not fn(): time.sleep(0.002); engine.check_alive(exception_if_dead=True)
def batch(node, reqs):
    out = {}
    for key, k in reqs.items():
        orig(node, callback=lambda a, p, key=key: None if p else out.__setitem__(key, a), error_callback=lambda a, key=key: out.__setitem__(key, None), priority=0, **k)
    wait(lambda: len(out) == len(reqs)); return out
files = sorted(glob.glob("docs/superpowers/specs/calibration-data/enigma-best-reduction/recon19/*.sgf"))
rows = []; size = (19, 19)
pts = [Move((x, y)).gtp() for x in range(19) for y in range(19)]
for f in files:
    for d in range(12):
        node = load_sgf_to_move(f, d); pl = node.next_player; sg = 1 if pl == "B" else -1
        hpq = batch(node, {"h": dict(visits=8, include_policy=True, ownership=False, extra_settings={"humanSLProfile": "rank_9d", "ignorePreRootHistory": False})})["h"]["humanPolicy"]
        hp = {g: hpq[(18 - Move.from_gtp(g).coords[1]) * 19 + Move.from_gtp(g).coords[0]] for g in pts}
        res = {}
        for name, (r, s, c) in V.items():
            node = load_sgf_to_move(f, d); root = node
            while root.parent: root = root.parent
            g = DebugGame(katrain=stub, engine=engine, move_tree=root); g.set_current_node(node); stub.game = g
            node.analyze(engine, visits=r); wait(lambda: node.analysis_complete)
            cur["c"] = c; st = Enigma19PlusStrategy(g, settings); best = node.candidate_moves[0]["move"]
            df = st._opening_deficit_move(pl); nat = st._opening_natural_move(Move.from_gtp(best, player=pl), pl)
            if s == "probe":
                cand = sorted([m for m in pts if hp[m] >= 0.02], key=lambda m: -hp[m])[:12]
                pr = batch(node, {m: dict(visits=c, include_policy=False, next_move=Move.from_gtp(m, player=pl), extra_settings={"ignorePreRootHistory": False}) for m in set(cand) | {best}})
                sc = {m: sg * a["rootInfo"]["scoreLead"] for m, a in pr.items() if a}
                b = sc[best]; good = {m for m in cand if b - sc[m] < 2.8} or {best}; n = len(good); t = len(cand)
            else:
                a = batch(node, {"s": dict(visits=s, include_policy=False, extra_settings={"ignorePreRootHistory": False, "wideRootNoise": 0.0})})["s"]
                sc = {m["move"]: sg * m["scoreLead"] for m in a["moveInfos"]}; b = max(sc.values())
                good = {m for m in sc if b - sc[m] < 2.8 and m != "pass"}; n = len(good); t = len(sc)
            mass = sum(hp.get(m, 0) for m in good)
            dist = {m: hp[m] / mass for m in good if hp[m] > 0} if mass else {best: 1.0}
            if nat is not None and best in dist: dist[nat[0].gtp()] = dist.get(nat[0].gtp(), 0) + dist.pop(best)
            if df is not None: dist = {df[0].gtp(): 1.0}
            res[name] = dict(dist=dist, best=best, nat=nat and nat[0].gtp(), df=df and df[0].gtp(), n=n, t=t, mass=mass)
        mv = {m for r in res.values() for m, p in r["dist"].items() if p >= 0.03} | {res["full"]["best"]}
        q = batch(load_sgf_to_move(f, d), {m: dict(visits=1000, include_policy=False, next_move=Move.from_gtp(m, player=pl), extra_settings={"ignorePreRootHistory": False}) for m in mv})
        ref = {m: sg * a["rootInfo"]["scoreLead"] for m, a in q.items()}; top = ref[res["full"]["best"]]
        for name, r in res.items():
            r["eloss"] = sum(p * (top - ref[m]) for m, p in r["dist"].items() if m in ref)
            r["worst"] = max([top - ref[m] for m, p in r["dist"].items() if p >= 0.03 and m in ref], default=0)
            r["pbest"] = r["dist"].get(res["full"]["best"], 0.0)
            r["tv"] = {o: 0.5 * sum(abs(r["dist"].get(m, 0) - res[o]["dist"].get(m, 0)) for m in set(r["dist"]) | set(res[o]["dist"])) for o in ("full", "full2", "full3")}
        rows.append(dict(f=os.path.basename(f), d=d, res=res))
engine.shutdown(finish=False)
json.dump(rows, open(sys.argv[1], "w"))
mean = lambda a: sum(a) / max(1, len(a))
for lab, sub in (("d0-3", [r for r in rows if r["d"] < 4]), ("d4-11", [r for r in rows if r["d"] >= 4])):
    print(lab, "n", len(sub))
    for name in V:
        rs = [r["res"][name] for r in sub]
        others = [o for o in ("full", "full2", "full3") if o != name]
        print(f"  {name:6s} TV {mean([mean([x['tv'][o] for o in others]) for x in rs]):.3f} cand {mean([x['n'] for x in rs]):5.1f}/{mean([x['t'] for x in rs]):5.1f} hpmass {mean([x['mass'] for x in rs]):.3f} E[loss] {mean([x['eloss'] for x in rs]):.3f} worst {max(x['worst'] for x in rs):.2f} P(best) {mean([x['pbest'] for x in rs]):.3f} natural {sum(bool(x['nat']) for x in rs)} deficit {sum(bool(x['df']) for x in rs)} best==full {mean([x['best'] == r['res']['full']['best'] for x, r in zip(rs, sub)]):.2f}")
