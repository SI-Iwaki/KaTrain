"""床なしの打ち直し出力から、劣勢演出の罠の qualifier と打った手の自手 hp を読み、床 1% を後掛けする。"""

import glob
import os
import re
import sys

sys.path.insert(0, sys.argv[1])
from parse_enigma import SCORE  # noqa: E402

for path in sorted(
    glob.glob(os.path.join(sys.argv[2], "replay_f0_d*.log")), key=lambda p: int(re.search(r"_d(\d+)\.", p).group(1))
):
    txt = open(path, encoding="utf-8", errors="replace").read().splitlines()
    hp = {}
    lead = None
    quals = None
    played = None
    move = None
    best = None
    for l in txt:
        m = SCORE.search(l) if "Score " in l else None
        if m:
            hp[m.group(1)] = float(m.group(8))
            if best is None:
                best = m.group(1)
        m = re.search(r"Over (\S+): .*own_hp=([\d.]+)", l)
        if m:
            hp.setdefault(m.group(1), float(m.group(2)))
        m = re.search(r"Underdog: window .*?lead=(-?[\d.]+)", l)
        if m:
            lead = float(m.group(1))
        m = re.search(r"Underdog: band.*qualifiers=\[(.*)\]", l)
        if m:
            quals = m.group(1)
        m = re.search(r"(Underdog|Gamble|Deviate|Overdraft): played (\S+)", l)
        if m:
            played = (m.group(1), m.group(2))
        m = re.match(r"Move: (\S+)", l)
        if m:
            move = m.group(1)
    qnames = re.findall(r"'?([A-T]\d{1,2})'?", quals or "")
    qhp = ", ".join(f"{q} {hp[q]*100:.1f}%" if q in hp else f"{q} ?" for q in qnames)
    survive = [q for q in qnames if q in hp and hp[q] >= 0.01]
    print(
        f"{os.path.basename(path)}: lead {lead} 打った {move} {played or '(最善手)'}"
        f"{' hp ' + format(hp[played[1]] * 100, '.1f') + '%' if played and played[1] in hp else ''}"
        f" | qualifiers [{qhp}] → 床1%で残る {survive}"
    )
