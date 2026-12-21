"""難解＋第2世代 Task 2（擬装自然度）の前後比較（KataGo 不要）。report_lowering_stock の結果を同じ局面（game, depth）で並べ、
着手経路ごとの手数と、通常の罠（kind "trap"）・最善手以外の手の自手 hp の帯・E・find・損を腕ごとに出す。

    python v2_task2_compare.py --old report-lowering-13ud50-keep13-20261221.json --new report-lowering-13ud50-task2-20261221.json
    python v2_task2_compare.py --old report-lowering-19a-v2t1-20261221.json report-lowering-19b-v2t1-20261221.json \
        --new report-lowering-19-task2-20261221.json

腕の名前は 旧 off/on → o_off/o_on、新 off/on → n_off/n_on（OFF はコード上同一＝n_off − o_off が揺れの物差し）。
一致率の差と区間は v2_task1_compare.py で出す。標準出力は ASCII のみ。
"""

import collections
import json
import statistics as st
import sys

i, j = sys.argv.index("--old"), sys.argv.index("--new")
old_files, new_files = sys.argv[i + 1 : j], sys.argv[j + 1 :]
old = [r for f in old_files for r in json.load(open(f, encoding="utf-8"))["rows"]]
new = [r for f in new_files for r in json.load(open(f, encoding="utf-8"))["rows"]]
key = lambda r: (r["game"], r["depth"])
O = {key(r): r for r in old}
pairs = [(O[key(r)], r) for r in new if key(r) in O]
print(f"paired turns {len(pairs)} (old {len(old)}, new {len(new)})")


def pick(pair, a):
    o, n = pair
    r = o if a[0] == "o" else n
    x = r["arms"][a[2:]]
    return r, x


def stats(label, items):
    """items: [(row, arm_entry)]。手の指標は row['met'][move]、最善手は row['met'][row['best']]。"""
    m = [(r, r["met"].get(x["move"]), r["met"].get(r["best"])) for r, x in items]
    m = [(r, a, b) for r, a, b in m if a is not None and b is not None]
    n = len(m)
    if not n:
        print(f"    {label}: 0")
        return
    hp = [a["hp"] for _, a, _ in m]
    e = [a["e"] for _, a, _ in m]
    f = [a["find"] for _, a, _ in m]
    loss = [max(0.0, a["loss"]) for _, a, _ in m]
    brk = sum(1 for _, a, b in m if b["e"] >= 0.5 and a["e"] < 0.7 * b["e"] - 1e-9)
    easy = sum(1 for _, a, _ in m if a["find"] >= 0.5)
    tiny = sum(1 for _, a, _ in m if a["e"] < 0.6 and a["find"] <= 0.25)

    def p(k):
        return f"{k} ({100.0 * k / n:.0f}%)"

    print(
        f"    {label}: n {n}  hp<5% {p(sum(h < 0.05 for h in hp))}  <2% {p(sum(h < 0.02 for h in hp))}  "
        f"<0.5% {p(sum(h < 0.005 for h in hp))}  >=25% {p(sum(h >= 0.25 for h in hp))}  mean hp {st.mean(hp):.3f}"
    )
    print(
        f"      E {st.mean(e):.2f}  find {st.mean(f):.3f}  loss {st.mean(loss):.2f}  | find>=0.5 {easy}  "
        f"small(E<0.6,find<=0.25) {tiny}  break(best E>=0.5, E<0.7b) {brk}"
    )


for a in ("o_off", "n_off", "o_on", "n_on"):
    items = [pick(p, a) for p in pairs]
    top1 = sum(1 for r, x in items if x["move"] == r["best"]) / len(items)
    kinds = collections.Counter(x.get("kind") for _, x in items)
    print(f"== {a}: top1 {100 * top1:.1f}%  kinds {dict(sorted(kinds.items()))}")
    stats("trap (normal deviation)", [(r, x) for r, x in items if x.get("kind") == "trap"])
    stats("all non-best moves", [(r, x) for r, x in items if x["move"] != r["best"]])

# 同じ局面で on の手が変わった手番
chg = [(p, pick(p, "o_on")[1]["move"], pick(p, "n_on")[1]["move"]) for p in pairs]
chg = [(p, a, b) for p, a, b in chg if a != b]
o_best = sum(1 for p, a, b in chg if a == p[1]["best"] or a == p[0]["best"])
n_best = sum(1 for p, a, b in chg if b == p[1]["best"])
print(f"on move changed in {len(chg)} turns (old played best {o_best}, new plays best {n_best})")
ck = collections.Counter((pick(p, "o_on")[1].get("kind"), pick(p, "n_on")[1].get("kind")) for p, _, _ in chg)
print("  kind old->new:", ", ".join(f"{k[0]}->{k[1]} {v}" for k, v in ck.most_common()))
