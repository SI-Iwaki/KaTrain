"""難解＋ 第2世代 Task 1 Step 4（spec 2026-12-21-enigma-plus-v2-core-logic-design.md §7）: extend-stock の検証済み entries に旧・新の出口を通して比べる（KataGo 不要）。"""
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

for size, f, smax, res in ((19, "extend-stock-19-20261220.json", 12.0, 10.0), (13, "extend-stock-13-20261220.json", 8.0, 6.0)):
    rows = json.load(open(os.path.join(D, f), encoding="utf-8"))
    for nad in (True, False):
        out = {}
        for name, mod in (("old", OLD), ("new", NEW)):
            picks = {}
            for i, r in enumerate(rows):
                ents = [dict(e, lead_after=e["lead"]) for e in r["entries"]]
                best = next((e for e in ents if e["gtp"] == r["best"]), None)
                if best is None:
                    continue
                cap = approx_cap(size, r["lead"], r["yose"])
                p = mod.enigma_report_fallback_pick(
                    ents, r["best"], lead=r["lead"], target=2.0, in_yose=r["yose"], min_wr=0.25 if size == 19 else 0.3,
                    surplus_max_loss=smax, forced_hp_guard=0.9, need_acc_drop=nad, min_own_hp=0.0, cap=cap,
                    surplus_reserve=res,
                )
                if p is not None:
                    picks[i] = (p, best, r)
            out[name] = picks
        o, n = out["old"], out["new"]
        print(f"== {size}路 need_acc_drop={nad} rows={len(rows)}")
        for name, picks in out.items():
            vals = list(picks.values())
            d1 = sum(1 for p, b, r in vals if b["e"] >= 1.0 and p["e"] < 0.7 * b["e"])
            dall = sum(1 for p, b, r in vals if destroys(p, b))
            left = [r["lead"] - p["loss"] for p, b, r in vals]
            print(f"  {name}: picks={len(vals)} destroy(bestE>=1)={d1} destroy(all rule)={dall} "
                  f"E={fmt([p['e'] for p,b,r in vals])} find={fmt([p['find'] for p,b,r in vals])} "
                  f"loss={fmt([p['loss'] for p,b,r in vals])} min_left={min(left) if left else float('nan'):+.1f}")
        lost = [i for i in o if i not in n]; gained = [i for i in n if i not in o]
        changed = [i for i in o if i in n and o[i][0]["gtp"] != n[i][0]["gtp"]]
        print(f"  old->new: lost={len(lost)} gained={len(gained)} changed={len(changed)}")
        lost_destroy = sum(1 for i in lost if destroys(o[i][0], o[i][1]))
        print(f"  lost picks that were destroying: {lost_destroy}/{len(lost)}; "
              f"lost E={fmt([o[i][0]['e'] for i in lost])} vs best E={fmt([o[i][1]['e'] for i in lost])}")
