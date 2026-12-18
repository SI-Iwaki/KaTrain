"""実戦ログ（盤面監視つき・難解＋）で「最善手を打ち、第一感が別の点」だった手番の、第一感と最善手の罠の質を並べる（KataGo 不要）。

罠の質 = その手を打ったときの相手の期待損失 E（9段の第一感の分布で重みづけた応手の損失・目）と、
正しい受けの見つけやすさ find_hp（損 0.3 目以内の応手のうち 9段の humanPolicy が最大のもの）。
どちらも戦略ログの Score 行の値（その手番に第一感がプローブされた場合だけ）。プローブされなかった・落とされた手番は理由を数える。
使い方: python instinct_quality.py <game_*.log> [...]
"""

import re
import statistics as st
import sys
from collections import Counter, defaultdict

cand_re = re.compile(r"盤面監視: (\S+) の候補 最善 ([^・\s]+)・第一感 ([^・\s]+)(?:・人間らしい手 ([^・\s]+))?")
tag_re = re.compile(r"^\[(Enigma(\d+)Plus\w*)\] ")
score_re = re.compile(
    r"Score (\S+): vloss=(-?[\d.]+) .*wr=([\d.]+)% E=(-?[\d.]+) .*find_hp=([\d.]+) own_hp=([\d.]+).* net=(-?[\d.]+)"
)

rows = defaultdict(list)
why = defaultdict(Counter)
for path in sys.argv[1:]:
    block, size = [], None
    for ln in open(path, encoding="utf-8", errors="replace"):
        ln = ln.rstrip("\n")
        m = tag_re.match(ln)
        if m:
            body = ln[m.end() :]
            if body.startswith("Waiting for regular analysis"):
                block, size = [], m.group(2)
            block.append(body)
            continue
        c = cand_re.search(ln)
        if not c or size is None:
            continue
        played, best, inst, human = c.groups()
        if played != best or inst == best:
            continue
        txt = "\n".join(block)
        sc = {s.group(1): s for s in (score_re.match(b) for b in block) if s}
        w = why[size]
        w["turns (best played, instinct differs)"] += 1
        if human and human != inst:
            w["instinct is a blunder (ring shows 人 elsewhere)"] += 1
        if "Opening handoff" in txt:
            w["opening handoff"] += 1
            continue
        if re.search(r"Pool: .*admissible=0\b", txt):
            w["pool empty (instinct over loss cap)"] += 1
            continue
        if inst not in sc:
            if re.search(rf"Drop {re.escape(inst)}: own hp", txt):
                w["dropped by natural floor"] += 1
            elif re.search(rf"Drop {re.escape(inst)}: verified loss", txt):
                w["dropped: verified loss over cap"] += 1
            else:
                w["not probed (outside shortlist / not searched)"] += 1
            continue
        b, i = sc.get(best), sc[inst]
        if b is None:
            w["best not scored (?)"] += 1
            continue
        dropped = bool(re.search(rf"DeltaE filter: dropped {re.escape(inst)}\b", txt))
        w["instinct scored" + (" (then dropped by delta-E floor)" if dropped else "")] += 1
        rows[size].append(
            dict(
                dE=float(i.group(4)) - float(b.group(4)),
                Ebest=float(b.group(4)),
                Einst=float(i.group(4)),
                fbest=float(b.group(5)),
                finst=float(i.group(5)),
                vloss=float(i.group(2)),
                dnet=float(i.group(7)) - float(b.group(7)),
            )
        )

for size in sorted(why):
    print(f"== {size}x{size}")
    for k, v in why[size].items():
        print(f"  {k:52s} {v:4d}")
    r = rows[size]
    if not r:
        continue
    print(f"  instinct vs best where both were scored (n={len(r)}):")
    for k, lab in (
        ("Ebest", "E of best"),
        ("Einst", "E of instinct"),
        ("fbest", "find_hp best"),
        ("finst", "find_hp instinct"),
        ("vloss", "instinct own loss"),
        ("dnet", "net instinct - best"),
    ):
        xs = [x[k] for x in r]
        print(f"    {lab:22s} median {st.median(xs):+.2f}  mean {st.mean(xs):+.2f}")
    print(f"    instinct E >= best E      : {sum(x['dE'] >= 0 for x in r)}/{len(r)}")
    print(f"    instinct E >= best E + 0.5: {sum(x['dE'] >= 0.5 for x in r)}/{len(r)}")
    print(f"    instinct reply harder (find lower): {sum(x['finst'] < x['fbest'] for x in r)}/{len(r)}")
    print(
        f"    both (E not lower AND reply not easier): {sum(x['dE'] >= 0 and x['finst'] <= x['fbest'] for x in r)}/{len(r)}"
    )
