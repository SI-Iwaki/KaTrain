"""13路の実戦の局面で、NN バッファ 19 と 13 の値を比べる（KataGo を直接起動。設定は触らない）。

使い方: python value13.py <13路の対局ログ> ...
合格の条件（測る前に決めた）: 向きをそろえた 19 と 13 の差の平均が、向きの乱数だけによる差の 1/5 以下・リードの差の偏りが 0.01 目以下。
"""

import json, os, random, re, statistics as st, subprocess, sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "enigma9-speed"))
from nnbuf_bench import Eng

pos = {}
for log in sys.argv[1:]:
    for line in open(log, encoding="utf-8", errors="replace"):
        m = re.match(r"Sending query QUERY:\d+: (\{.*\})", line)
        if m:
            d = json.loads(m.group(1))
            if d.get("boardXSize") == 13 and d.get("boardYSize") == 13 and not d.get("initialStones"):
                pos[json.dumps(d["moves"])] = d["moves"]
pos = list(pos.values())
random.Random(1).shuffle(pos)
pos = pos[:300]
print("positions", len(pos), "moves min/median/max", min(map(len, pos)), st.median(map(len, pos)), max(map(len, pos)))
B13 = "maxBoardXSizeForNNBuffer=13,maxBoardYSizeForNNBuffer=13"
vram = lambda: int(
    subprocess.run(
        ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"], capture_output=True, text=True
    ).stdout
)


def run(override, search=0):
    before = vram()
    e = Eng(override)
    bad = lambda rs: [r for r in rs if "rootInfo" not in r]
    clean = e.wait([e.send(m, 1, own=True, size=13) for m in pos])
    human = e.wait([e.send(m, 1, hp=True, size=13) for m in pos])
    deep = e.wait([e.send(m, 500, size=13) for m in pos[:search]])
    assert not bad(clean + human + deep), bad(clean + human + deep)[:1]
    print(f"  [{override or 'default'}] VRAM +{vram() - before} MiB", flush=True)
    e.close()
    return clean, human, deep


def report(tag, x, y):
    lead = [q["rootInfo"]["rawLead"] - p["rootInfo"]["rawLead"] for p, q in zip(x[0], y[0])]
    p99 = lambda v: sorted(v)[int(len(v) * 0.99)]
    print(
        f"{tag}: lead signed {st.mean(lead):+.4f} abs {st.mean(map(abs, lead)):.4f} p99 {p99(list(map(abs, lead))):.4f}",
        end="",
    )
    for name, i, key in (
        ("winrate", 0, None),
        ("policy", 0, "policy"),
        ("humanPolicy", 1, "humanPolicy"),
        ("ownership", 0, "ownership"),
    ):
        if key is None:
            d = [abs(p["rootInfo"]["rawWinrate"] - q["rootInfo"]["rawWinrate"]) for p, q in zip(x[i], y[i])]
        else:  # 1 局面の中で最も違う点
            d = [max(abs(u - v) for u, v in zip(p[key], q[key])) for p, q in zip(x[i], y[i])]
        print(f" | {name} mean {st.mean(d):.5f} p99 {p99(d):.5f}", end="")
    print()
    if x[2]:
        d = [abs(p["rootInfo"]["scoreLead"] - q["rootInfo"]["scoreLead"]) for p, q in zip(x[2], y[2])]
        same = sum(p["moveInfos"][0]["move"] == q["moveInfos"][0]["move"] for p, q in zip(x[2], y[2]))
        print(f"    500 visits: lead abs {st.mean(d):.3f} max {max(d):.3f} same best {same}/{len(d)}", flush=True)


F = "nnRandomize=false"
a, a2, b = run(F, 100), run(F, 100), run(F + "," + B13, 100)
report("same symmetry 19 vs 19", a, a2)
report("same symmetry 19 vs 13", a, b)
r1, r2, r3 = run("nnRandSeed=r1"), run("nnRandSeed=r2"), run(B13 + ",nnRandSeed=r3")
report("random symmetry 19 vs 19", r1, r2)
report("random symmetry 19 vs 13", r1, r3)
