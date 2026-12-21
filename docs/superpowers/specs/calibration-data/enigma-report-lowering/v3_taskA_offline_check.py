"""難解＋ 第3世代 Task A（spec 2026-12-21-enigma-plus-v3-competitive-lowering-design.md §4.2・§4.3）のオフライン検算。

extend-stock の検証済み entries（実戦の同じ局面・KataGo 不要）に、出口 `enigma_report_fallback_pick` を
  old   = 第3世代の前（dea96996）の ai.py
  no1b  = Task A から分岐 (1b) だけを外したもの（確保ラインの引き下げ・ヨセの目標・半強制帯の緩和は入る）
  new   = Task A
で通して比べる。確保ラインは old が盤の通常値（19路 10 / 13路 6）、no1b / new は need_acc_drop の手番で低い値（2.5 / 1.5）。
設定は 2 組: "now" = 現在のユーザー設定（19路 surplus 12・guard 0.9 / 13路 surplus 8・guard 0.9・max_loss 1.5）、
"taskC" = spec §6 の Task C の値（19路 surplus 15・guard 0.95 / 13路 surplus 10・guard 0.95・max_loss 6）。
数えるもの: 出口の手数・損 >= 3.5 目・find > 0.5・hp < 4%・hp < 2.5%・罠を壊す手（盤の TRAP_KEEP の要求 E 未満）。
使い方: python v3_taskA_offline_check.py > v3-taskA-offline-20261221.txt
"""

import importlib.util
import json
import os
import statistics as st
import subprocess
import sys
import tempfile

os.environ["KIVY_NO_ARGS"] = "1"
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "..", ".."))
sys.path.insert(0, ROOT)
from katrain.core import ai as NEW  # noqa: E402


def _load(name, src):
    path = os.path.join(tempfile.mkdtemp(), f"{name}.py")
    open(path, "wb").write(src)
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


OLD = _load(
    "ai_old",
    subprocess.run(["git", "-C", ROOT, "show", "dea96996:katrain/core/ai.py"], capture_output=True, check=True).stdout,
)
_new_src = open(os.path.join(ROOT, "katrain", "core", "ai.py"), "rb").read()
_line = b"                if hp_1b_ok and find_1b_ok:"
assert _new_src.count(_line) == 1
NO1B = _load("ai_no1b", _new_src.replace(_line, b"                if False:"))
D = os.path.join(ROOT, "docs", "superpowers", "specs", "calibration-data", "enigma-opening-deficit")

SETTINGS = {
    # size: {arm: (surplus_trap_max_loss, forced_hp_guard, max_loss, large_lead_max_loss, target)}
    19: {"now": (12.0, 0.9, 10.0, 14.0, 2.0), "taskC": (15.0, 0.95, 10.0, 14.0, 2.0)},
    13: {"now": (8.0, 0.9, 1.5, 8.0, 1.5), "taskC": (10.0, 0.95, 6.0, 8.0, 1.5)},
}
RESERVE = {19: (10.0, 2.5), 13: (6.0, 1.5)}
CLS = {19: NEW.Enigma19PlusStrategy, 13: NEW.Enigma13PlusStrategy}


def approx_cap(lead, yose, max_loss, large, target):
    if yose:
        return min(max_loss, lead - target)
    b = lead - target
    return max(max_loss, min(b, large)) if b > max_loss else max_loss


def breaks(p, best, tk):
    if best["e"] >= 0.5:
        return p["e"] < tk["ratio"] * min(best["e"], tk["e_cap"]) - 1e-9
    return p["e"] < best["e"] - 0.2 - 1e-9


def fmt(xs):
    return f"{st.mean(xs):.2f}" if xs else "-"


for size, fname in ((19, "extend-stock-19-20261220.json"), (13, "extend-stock-13-20261220.json")):
    rows = json.load(open(os.path.join(D, fname), encoding="utf-8"))
    tk = CLS[size].TRAP_KEEP
    for sname, (smax, guard, max_loss, large, target) in SETTINGS[size].items():
        for nad in (True, False):
            out = {}
            for arm, mod in (("old", OLD), ("no1b", NO1B), ("new", NEW)):
                picks = {}
                for i, r in enumerate(rows):
                    ents = [dict(e, lead_after=e["lead"]) for e in r["entries"]]
                    best = next((e for e in ents if e["gtp"] == r["best"]), None)
                    if best is None:
                        continue
                    reserve = RESERVE[size][1] if (arm != "old" and nad) else RESERVE[size][0]
                    p = mod.enigma_report_fallback_pick(
                        ents,
                        r["best"],
                        lead=r["lead"],
                        target=target,
                        in_yose=r["yose"],
                        min_wr=0.25 if size == 19 else 0.3,
                        surplus_max_loss=smax,
                        forced_hp_guard=guard,
                        need_acc_drop=nad,
                        min_own_hp=0.0,
                        cap=approx_cap(r["lead"], r["yose"], max_loss, large, target),
                        surplus_reserve=reserve,
                        trap_keep=tk,
                    )
                    if p is not None:
                        picks[i] = (p, best, r)
                out[arm] = picks
            print(f"== {size} settings={sname} need_acc_drop={nad} rows={len(rows)}")
            for arm, picks in out.items():
                v = list(picks.values())
                print(
                    f"  {arm:5s} picks={len(v):3d} loss>=3.5={sum(1 for p, b, r in v if p['loss'] >= 3.5):3d} "
                    f"find>0.5={sum(1 for p, b, r in v if p['find'] > 0.5 + 1e-9):2d} "
                    f"find>0.45={sum(1 for p, b, r in v if p['find'] > 0.45 + 1e-9):2d} "
                    f"hp<4%={sum(1 for p, b, r in v if p['own_hp'] < 0.04 - 1e-9):2d} "
                    f"hp<2.5%={sum(1 for p, b, r in v if p['own_hp'] < 0.025 - 1e-9):2d} "
                    f"trap_break={sum(1 for p, b, r in v if breaks(p, b, tk)):2d} "
                    f"E={fmt([p['e'] for p, b, r in v])} find={fmt([p['find'] for p, b, r in v])} "
                    f"hp={fmt([p['own_hp'] for p, b, r in v])} loss={fmt([p['loss'] for p, b, r in v])} "
                    f"sum_loss={sum(p['loss'] for p, b, r in v):.1f} yose={sum(1 for p, b, r in v if r['yose'])} "
                    f"min_left={min([r['lead'] - p['loss'] for p, b, r in v] or [float('nan')]):+.1f}"
                )
            gained = [i for i in out["new"] if i not in out["no1b"]]
            g = [out["new"][i] for i in gained]
            print(
                f"  (1b) gained over no1b: {len(gained)}  E={fmt([p['e'] for p, b, r in g])} "
                f"find={fmt([p['find'] for p, b, r in g])} hp={fmt([p['own_hp'] for p, b, r in g])} "
                f"loss={fmt([p['loss'] for p, b, r in g])} best_E={fmt([b['e'] for p, b, r in g])} "
                f"best_hp={fmt([b['own_hp'] for p, b, r in g])}"
            )
            lost = [i for i in out["old"] if i not in out["new"]]
            print(
                f"  old->new lost={len(lost)} changed={sum(1 for i in out['old'] if i in out['new'] and out['new'][i][0]['gtp'] != out['old'][i][0]['gtp'])}"
            )
            for i in lost[:8]:
                p, b, r = out["old"][i]
                print(
                    f"    lost: lead {r['lead']:+.1f} yose={int(r['yose'])} best E {b['e']:.2f} hp {b['own_hp']:.2f} -> {p['gtp']} loss {p['loss']:.2f} E {p['e']:.2f} find {p['find']:.2f} hp {p['own_hp']:.3f}"
                )
