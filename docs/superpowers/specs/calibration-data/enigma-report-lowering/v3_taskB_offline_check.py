"""難解＋第3世代 Task B のオフライン検算（KataGo 不要・数秒）: 序盤の劣勢の hp の下限の緩和（`enigma_deficit_pick(hard_mode=True)`）。

    python v3_taskB_offline_check.py > v3-taskB-offline-20261221.txt

入力は v2_task3_offline_check.py と同じ ../enigma-opening-deficit/deficit-swap-stock-{real,13-real}-20261220.json（序盤の劣勢の窓の
AI の手番・子局面で検証済みの候補 entries つき）。手番ごとに Task A の時点（d2bd921f）の `enigma_deficit_pick` と現在の本体を
hard_mode=True で呼び、打つ手の数・損・E・find・own_hp を比べる。forced_hp_guard は今の 0.90 と Task C の 0.95 の 2 通り。

限界: 在庫を取ったときの事前抽出は 9段 hp >= 5%（最善手が 50% 以上なら 15%）なので、Task B で新たに読む hp 2.5〜5% の手は入っていない
＝難しい手の下限 2.5% の効果は数えられない（数えられるのは 通常の下限 10%→4%・本命の手番の 15%→4%・難しい手の損 6 目→max_loss・
E の比 0.3→0.2）。延長区間（窓の手数の後）の手番は在庫に無い＝延長の効果は Task C の自己対局で測る。局面は棋譜のまま。標準出力は ASCII のみ。
"""

import importlib.util
import json
import os
import statistics as st
import subprocess
import sys
import tempfile

os.environ["KIVY_NO_ARGS"] = "1"
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", "..", "..", ".."))
sys.path.insert(0, ROOT)
from katrain.core.ai import ENIGMA9_NATURAL_FORCED_HP, enigma_deficit_pick  # noqa: E402

OLD_REV = "d2bd921f"
D = os.path.join(HERE, "..", "enigma-opening-deficit")


def load_old():
    src = subprocess.run(
        ["git", "show", f"{OLD_REV}:katrain/core/ai.py"], cwd=ROOT, capture_output=True, check=True
    ).stdout
    path = os.path.join(tempfile.mkdtemp(), "ai_taskA.py")
    open(path, "wb").write(src)
    spec = importlib.util.spec_from_file_location("ai_taskA", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.enigma_deficit_pick


OLD_PICK = load_old()


def stats(name, ps):
    if not ps:
        print(f"  {name}: fires 0")
        return
    m = lambda k: st.mean(p[k] for p, _b in ps)  # noqa: E731
    brk = sum(1 for p, b in ps if b["e"] >= 1.0 and p["e"] < 0.7 * b["e"] - 1e-9)
    print(
        f"  {name}: fires {len(ps)}  loss {m('loss'):.2f}  E {m('e'):.2f}  find {m('find'):.3f}  own_hp {m('own_hp'):.3f}  "
        f"loss>=3.5 {sum(p['loss'] >= 3.5 for p, _ in ps)}  loss>6 {sum(p['loss'] > 6.0 for p, _ in ps)}  "
        f"hp<10% {sum(p['own_hp'] < 0.10 for p, _ in ps)}  hp<5% {sum(p['own_hp'] < 0.05 for p, _ in ps)}  "
        f"find>=0.5 {sum(p['find'] >= 0.5 for p, _ in ps)}  find>=0.7 {sum(p['find'] >= 0.7 for p, _ in ps)}  "
        f"break(bestE>=1, E<0.7b) {brk}"
    )


def run(fname, limit, max_loss, guard):
    rows = json.load(open(os.path.join(D, fname), encoding="utf-8"))
    old, new, changed, lost, gained, skipped = [], [], 0, 0, 0, 0
    gained_rows = []
    for r in rows:
        ents = r["entries"]
        best = next((c for c in ents if c["gtp"] == r["best"]), None)
        if best is None:
            continue
        if best["own_hp"] >= guard:
            skipped += 1
            continue
        semi = best["own_hp"] >= ENIGMA9_NATURAL_FORCED_HP - 1e-9
        p0, _g = OLD_PICK(ents, r["best"], limit, max_loss, semi_forced=semi, hard_mode=True)
        p1, _g = enigma_deficit_pick(ents, r["best"], limit, max_loss, semi_forced=semi, hard_mode=True)
        if p0 is not None:
            old.append((p0, best))
        if p1 is not None:
            new.append((p1, best))
        if p0 is not None and p1 is not None and p0["gtp"] != p1["gtp"]:
            changed += 1
        if p0 is not None and p1 is None:
            lost += 1
        if p0 is None and p1 is not None:
            gained += 1
            gained_rows.append(p1)
    print(
        f"== {fname}: turns {len(rows)} (best hp >= {guard:.2f}: {skipped} skipped)  limit {limit}  max_loss {max_loss}"
    )
    stats("Task A (d2bd921f)", old)
    stats("Task B (now)     ", new)
    print(f"  A -> B: changed {changed}  no longer fires {lost}  newly fires {gained}")
    if gained_rows:
        print(
            f"  newly fired: loss {st.mean(p['loss'] for p in gained_rows):.2f}  E {st.mean(p['e'] for p in gained_rows):.2f}  "
            f"find {st.mean(p['find'] for p in gained_rows):.3f}  own_hp {st.mean(p['own_hp'] for p in gained_rows):.3f}"
        )


for guard in (0.90, 0.95):
    print(f"#### forced_hp_guard {guard:.2f}")
    run("deficit-swap-stock-real-20261220.json", 25.0, 15.0, guard)
    run("deficit-swap-stock-13-real-20261220.json", 10.0, 8.0, guard)
