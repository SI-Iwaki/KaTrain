"""swaps_out の katrain_debug 出力から、局面ごとに 床 OFF / 0.005 の選択手とその own_hp・vloss・prox を並べる。"""
import glob
import os
import re
import sys

OUT = sys.argv[1]
ACTUAL = {  # (game, depth): (実戦の決定手, ユーザーが差し替えた手)
    ("011552", 52): ("O10", "B14"),
    ("011552", 146): ("J3", "L5"),
    ("011552", 152): ("C5", "N6"),
    ("122129", 65): ("R2", "N15"),
    ("122129", 73): ("R2", "K14"),
    ("122129", 77): ("R2", "N9"),
    ("122129", 147): ("T8", "T9"),
    ("122129", 157): ("H15", "H1"),
    ("122129", 161): ("J14", "G2"),
    ("122129", 163): ("J15", "G4"),
}


def parse(path):
    txt = open(path, encoding="utf-8", errors="replace").read()
    m = re.search(r"^Move: (\S+)", txt, re.M)
    move = m.group(1) if m else "?"
    expl = re.search(r"^Explanation: (.*)$", txt, re.M)
    info = {}
    for mm in re.finditer(r"\] (Score|Over) (\S+): vloss=(-?[\d.]+).*?(?:own_hp=([\d.]+))?.*?(?:prox=([\d.]+))?", txt):
        pass
    for line in txt.splitlines():
        ms = re.search(r"\] Score (\S+): vloss=(-?[\d.]+).*own_hp=([\d.]+).*prox=([\d.]+).*net=(-?[\d.]+)", line)
        if ms:
            info[ms.group(1)] = f"vloss {float(ms.group(2)):.2f} hp {float(ms.group(3))*100:.1f}% prox {ms.group(4)}"
        mo = re.search(r"\] Over (\S+): vloss=(-?[\d.]+).*la=(\S+).*own_hp=([\d.]+)", line)
        if mo:
            info[mo.group(1)] = f"vloss {float(mo.group(2)):.2f} hp {float(mo.group(4))*100:.1f}% (over, la {mo.group(3)})"
    drops = re.findall(r"Drop (\S+): own hp", txt)
    secs = re.findall(r"着手決定に ([\d.]+) 秒", txt)
    return move, (expl.group(1)[:110] if expl else ""), info, drops, secs[-1] if secs else "?"


for (g, d), (actual, swap) in ACTUAL.items():
    row = [f"{g} d{d}: actual {actual} -> user {swap}"]
    for fl in ("0.0", "0.005", "0.01", "0.02"):
        p = os.path.join(OUT, f"game_20261217_{g}_d{d}_f{fl}.txt")
        if not os.path.exists(p):
            row.append(f"  floor {fl}: (missing)")
            continue
        move, expl, info, drops, secs = parse(p)
        row.append(f"  floor {fl}: {move} [{info.get(move, '-')}] {secs}s drops={len(drops)} | {expl}")
    print("\n".join(row))
