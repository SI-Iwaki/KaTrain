"""盤面監視ログで「最善手を打ち、第一感が別の点」だった手番ごとに、第一感が戦略のどこで落ちたかを出す。"""

import re
import sys

path = sys.argv[1]
lines = open(path, encoding="utf-8", errors="replace").read().splitlines()
cand_re = re.compile(r"盤面監視: (\S+) の候補 最善 ([^・\s]+)・第一感 ([^・\s]+)(?:・人間らしい手 ([^・\s]+))?")
tag_re = re.compile(r"^\[(Enigma\d+Plus\w*|VeilOpen\w*)\] ")

block = []
for ln in lines:
    m = tag_re.match(ln)
    if m:
        body = ln[m.end() :]
        if body.startswith("Waiting for regular analysis"):
            block = []
        block.append(body)
        continue
    c = cand_re.search(ln)
    if not c:
        continue
    played, best, inst, human = c.groups()
    if played != best or inst == best:
        block_prev = block
        continue
    print(f"=== played/best {best}  instinct {inst}  human {human}")
    hit = False
    for b in block:
        if re.search(rf"(Score|Drop|Over) {re.escape(inst)}:", b) or f"dropped {inst} " in b:
            print("   ", b[:200])
            hit = True
        elif b.startswith(f"Score {best}:"):
            print("   ", b[:200])
        elif (
            b.startswith(("Pool:", "Opening handoff", "Best move wins", "Endgame", "Spend:", "Band:"))
            or "playing best" in b
        ):
            print("   ", b[:160])
    if not hit:
        print("    (instinct not probed: not in pool/shortlist)")
