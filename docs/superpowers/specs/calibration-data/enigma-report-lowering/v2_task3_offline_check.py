"""難解＋第2世代 Task 3 のオフライン検算（KataGo 不要・数秒）: 序盤の劣勢の選び方（`enigma_deficit_pick(hard_mode=True)`）。

    python v2_task3_offline_check.py > v2-task3-offline-20261221.txt

入力は ../enigma-opening-deficit/deficit-swap-stock-{real,13-real}-20261220.json（序盤の劣勢の窓の AI の手番・子局面で検証済みの
候補 entries つき・レポート引き下げより前の対局）。手番ごとに本体の `enigma_deficit_pick` を hard_mode=False（従来）と True（Task 3）で
呼び、打つ手の数・損・E・find と、受けやすい手（find >= 0.5 / 0.7）・罠を壊す手（最善手の E >= 1 で E < 0.7 倍）の数を比べる。
設定はローカルの値（19路: 窓 110 手・limit 25・1 手 15 目、13路: 50 手・limit 10・1 手 8 目）。forced_hp_guard 0.9 で最善手の 9段 hp が
[0.70, 0.90) の手番は semi_forced（本体と同じ）。局面は棋譜のまま＝手が変わった後の展開は入らない。標準出力は ASCII のみ。
"""

import json
import os
import statistics as st
import sys

os.environ["KIVY_NO_ARGS"] = "1"
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", "..", "..", ".."))
sys.path.insert(0, ROOT)
from katrain.core.ai import ENIGMA9_NATURAL_FORCED_HP, enigma_deficit_pick  # noqa: E402

D = os.path.join(HERE, "..", "enigma-opening-deficit")
GUARD = 0.9


def stats(name, ps):
    if not ps:
        print(f"  {name}: fires 0")
        return
    m = lambda k: st.mean(p[k] for p, _b in ps)  # noqa: E731
    brk = sum(1 for p, b in ps if b["e"] >= 1.0 and p["e"] < 0.7 * b["e"] - 1e-9)
    print(
        f"  {name}: fires {len(ps)}  loss {m('loss'):.2f}  E {m('e'):.2f}  find {m('find'):.3f}  own_hp {m('own_hp'):.3f}  "
        f"find>=0.7 {sum(p['find'] >= 0.7 for p, _ in ps)}  find>=0.5 {sum(p['find'] >= 0.5 for p, _ in ps)}  "
        f"break(bestE>=1, E<0.7b) {brk}  E<0.5 {sum(p['e'] < 0.5 for p, _ in ps)}"
    )


def run(fname, limit, max_loss):
    rows = json.load(open(os.path.join(D, fname), encoding="utf-8"))
    old, new, changed, lost, gained = [], [], 0, 0, 0
    skipped_forced = 0
    for r in rows:
        ents = r["entries"]
        best = next((c for c in ents if c["gtp"] == r["best"]), None)
        if best is None:
            continue
        if best["own_hp"] >= GUARD:
            skipped_forced += 1
            continue
        semi = best["own_hp"] >= ENIGMA9_NATURAL_FORCED_HP - 1e-9
        p0, _g = enigma_deficit_pick(ents, r["best"], limit, max_loss, semi_forced=semi)
        p1, _g = enigma_deficit_pick(ents, r["best"], limit, max_loss, semi_forced=semi, hard_mode=True)
        if p0 is not None:
            old.append((p0, best))
        if p1 is not None:
            new.append((p1, best))
        if p0 is not None and p1 is not None and p0["gtp"] != p1["gtp"]:
            changed += 1
        lost += p0 is not None and p1 is None
        gained += p0 is None and p1 is not None
    print(
        f"== {fname}: turns {len(rows)} (best hp >= {GUARD}: {skipped_forced} skipped)  limit {limit}  max_loss {max_loss}"
    )
    stats("old (hard_mode=False)", old)
    stats("new (hard_mode=True) ", new)
    print(f"  old -> new: changed {changed}  no longer fires {lost}  newly fires {gained}")
    print(
        f"  old picks that were easy (find>=0.5, E<1.5) "
        f"{sum(1 for p, b in old if p['find'] >= 0.5 and p['e'] < 1.5)} of {len(old)} old picks"
    )


if __name__ == "__main__":
    run("deficit-swap-stock-real-20261220.json", 25.0, 15.0)
    run("deficit-swap-stock-13-real-20261220.json", 10.0, 8.0)
