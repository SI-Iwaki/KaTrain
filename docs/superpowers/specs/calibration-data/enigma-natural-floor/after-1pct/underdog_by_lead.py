"""劣勢演出の罠の窓をリード帯（<3 / 3-6 / >=6）で層別し、帯の候補の自手 hp と qualifier の有無を局ごとに並べる。

使い方: python underdog_by_lead.py <parse_enigma.py のあるディレクトリ> <ログ>...
帯の候補 = Score 行と Drop 行のうち lead < vloss <= lead + 3（劣勢演出の帯 [-3, 0)）。

注意: 床で落ちた手（Drop … own hp）は vloss つきの行だけを数える。2026-12-20 の高速化より後のログには vloss が出ないので 0 件になる。
"""
import os
import re
import sys

sys.path.insert(0, sys.argv[1])
from parse_enigma import SCORE  # noqa: E402

for path in sys.argv[2:]:
    lines = open(path, encoding="utf-8", errors="replace").read().splitlines()
    cur = None
    wins = []
    for l in lines:
        if "Generating move using" in l:
            cur = {"lead": None, "c": {}, "q": "", "played": None}
            continue
        if cur is None:
            continue
        m = re.search(r"Underdog: window .*?lead=(-?[\d.]+)", l)
        if m:
            cur["lead"] = float(m.group(1))
        if "Strategy] Score " in l:
            m = SCORE.search(l)
            if m:
                cur["c"][m.group(1)] = (float(m.group(2)), float(m.group(8)))
        m = re.search(r"Drop (\S+): own hp ([\d.]+) < floor [\d.]+ \(vloss (-?[\d.]+)", l)
        if m:
            cur["c"][m.group(1)] = (float(m.group(3)), float(m.group(2)))
        m = re.search(r"Underdog: band.*qualifiers=\[(.*)\]", l)
        if m:
            cur["q"] = m.group(1)
        if "Underdog: played" in l:
            cur["played"] = l.split("played ")[1].split()[0]
        if l.startswith("Move generation complete:"):
            if cur["lead"] is not None:
                wins.append(cur)
            cur = None
    g = os.path.basename(path)
    for lo, hi in [(-99, 3), (3, 6), (6, 99)]:
        ws = [w for w in wins if lo <= w["lead"] < hi]
        band = [(v, h) for w in ws for v, h in w["c"].values() if w["lead"] < v <= w["lead"] + 3]
        print(
            f"{g} lead[{lo},{hi}) 窓{len(ws):2d} 帯候補 hp>=1% {sum(h >= 0.01 for _, h in band):3d} "
            f"hp<1% {sum(h < 0.01 for _, h in band):3d} qualifiersあり {sum(bool(w['q']) for w in ws):2d} "
            f"打った {sum(bool(w['played']) for w in ws):2d}"
        )
    print("   lead 列（*=罠を打った）:", " ".join(f"{w['lead']:.1f}{'*' if w['played'] else ''}" for w in wins))
