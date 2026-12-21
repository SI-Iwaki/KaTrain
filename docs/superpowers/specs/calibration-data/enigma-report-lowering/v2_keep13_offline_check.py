"""難解＋ 第2世代 Task 1 の 13路だけの緩和（spec 2026-12-21-enigma-plus-v2-core-logic-design.md §7）: extend-stock の検証済み entries に
旧版（40f65eac）・Task 1（72141dcb・0.7 倍）・現行コードの盤の組（Enigma13PlusStrategy.TRAP_KEEP）の出口を通して比べる（KataGo 不要）。19路は盤の組が Task 1 と同じ＝同一を確かめる。"""
import importlib.util, json, os, statistics as st, sys
os.environ["KIVY_NO_ARGS"] = "1"
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "..", ".."))
sys.path.insert(0, ROOT)
from katrain.core import ai as NEW  # noqa
# 旧版 = Task 1 の直前のコミット 40f65eac の ai.py（git show で一時ファイルへ書き出して読む）
import subprocess, tempfile
_old_src = subprocess.run(["git", "-C", ROOT, "show", "40f65eac:katrain/core/ai.py"], capture_output=True, check=True).stdout
_tmp = os.path.join(tempfile.mkdtemp(), "ai_old.py"); open(_tmp, "wb").write(_old_src)
spec = importlib.util.spec_from_file_location("ai_old", _tmp)
OLD = importlib.util.module_from_spec(spec); spec.loader.exec_module(OLD)
# Task 1 = 72141dcb の ai.py（13路の緩和の前）。現行コードの既定の組と比べ、19路が手ごとに同一かを確かめる
_t1_src = subprocess.run(["git", "-C", ROOT, "show", "72141dcb:katrain/core/ai.py"], capture_output=True, check=True).stdout
_tmp1 = os.path.join(tempfile.mkdtemp(), "ai_task1.py"); open(_tmp1, "wb").write(_t1_src)
spec1 = importlib.util.spec_from_file_location("ai_task1", _tmp1)
T1 = importlib.util.module_from_spec(spec1); spec1.loader.exec_module(T1)
D = os.path.join(ROOT, r"docs\superpowers\specs\calibration-data\enigma-opening-deficit")

def approx_cap(size, lead, yose):
    ml, large, target = {13: (1.5, 8.0, 2.0), 19: (10.0, 14.0, 2.0)}[size]
    if yose:
        return min(ml, lead - target)
    b = lead - target
    return max(ml, min(b, large)) if b > ml else ml

def destroys(p, best):
    if best["e"] >= 0.5:
        return p["e"] < 0.7 * best["e"] - 1e-9
    return p["e"] < best["e"] - 0.2 - 1e-9 or p["find"] > 0.5 + 1e-9

def fmt(xs):
    return f"{st.mean(xs):.2f}" if xs else "-"


def find_band(xs):
    a = sum(1 for x in xs if x <= 0.25); b = sum(1 for x in xs if 0.25 < x <= 0.5); c = sum(1 for x in xs if x > 0.5)
    return f"{a}/{b}/{c}"

for size, f, smax, res, cls in ((19, "extend-stock-19-20261220.json", 12.0, 10.0, NEW.Enigma19PlusStrategy),
                                (13, "extend-stock-13-20261220.json", 8.0, 6.0, NEW.Enigma13PlusStrategy)):
    rows = json.load(open(os.path.join(D, f), encoding="utf-8"))
    for nad in (True, False):
        out = {}
        arms = (("old", OLD.enigma_report_fallback_pick, {}), ("task1", T1.enigma_report_fallback_pick, {}),
                ("board", NEW.enigma_report_fallback_pick, {"trap_keep": cls.TRAP_KEEP}))
        for name, fn, kw in arms:
            picks = {}
            for i, r in enumerate(rows):
                ents = [dict(e, lead_after=e["lead"]) for e in r["entries"]]
                best = next((e for e in ents if e["gtp"] == r["best"]), None)
                if best is None:
                    continue
                p = fn(ents, r["best"], lead=r["lead"], target=2.0, in_yose=r["yose"], min_wr=0.25 if size == 19 else 0.3,
                       surplus_max_loss=smax, forced_hp_guard=0.9, need_acc_drop=nad, min_own_hp=0.0,
                       cap=approx_cap(size, r["lead"], r["yose"]), surplus_reserve=res, **kw)
                if p is not None:
                    picks[i] = (p, best, r)
            out[name] = picks
        print(f"== {size} need_acc_drop={nad} rows={len(rows)} board profile={'13' if cls.TRAP_KEEP is NEW.ENIGMA_REPORT_TRAP_KEEP_13 else 'default'}")
        for name, picks in out.items():
            v = list(picks.values())
            trap = [(p, b) for p, b, r in v if b["e"] >= 0.5]
            print(f"  {name:6s} picks={len(v)} find<=.25/.25-.5/>.5={find_band([p['find'] for p,b,r in v])} "
                  f"(best E>=0.5: {find_band([p['find'] for p,b in trap])}) "
                  f"E<0.7best(bestE>=1)={sum(1 for p,b,r in v if b['e']>=1 and p['e']<0.7*b['e'])} "
                  f"E<0.5min(best,2.5)={sum(1 for p,b in trap if p['e']<0.5*min(b['e'],2.5)-1e-9)} "
                  f"E={fmt([p['e'] for p,b,r in v])} find={fmt([p['find'] for p,b,r in v])} loss={fmt([p['loss'] for p,b,r in v])} "
                  f"min_left={min([r['lead']-p['loss'] for p,b,r in v] or [float('nan')]):+.1f}")
        t1, bd = out["task1"], out["board"]
        same = all(i in bd and bd[i][0]["gtp"] == t1[i][0]["gtp"] for i in t1) and len(t1) == len(bd)
        # 勝勢の差し替えの前段（keep_trap）も手ごとに比べる
        kt_same = all(
            [c["gtp"] for c in T1.enigma_report_keep_trap(r["entries"], r["best"])]
            == [c["gtp"] for c in NEW.enigma_report_keep_trap(r["entries"], r["best"], cls.TRAP_KEEP)]
            for r in rows
        )
        print(f"  keep_trap task1 vs board identical on all {len(rows)} rows: {kt_same}")
        gained = [i for i in bd if i not in t1]; changed = [i for i in t1 if i in bd and bd[i][0]["gtp"] != t1[i][0]["gtp"]]
        print(f"  task1->board identical={same} gained={len(gained)} changed={len(changed)} lost={sum(1 for i in t1 if i not in bd)}")
        for i in gained + changed:
            p, b, r = bd[i]
            print(f"    +{r['lead']:.1f} yose={int(r['yose'])} best E {b['e']:.2f} find {b['find']:.2f} -> E {p['e']:.2f} find {p['find']:.2f} loss {p['loss']:.2f}")
