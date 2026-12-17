import json, sys
from collections import Counter
rows = json.load(open(sys.argv[1], encoding="utf-8"))
print(len(rows), Counter((r["kind"], "swap" in r) for r in rows))
def bucket(h):
    for t in (0.005, 0.02, 0.05, 0.1, 0.25, 1.01):
        if h < t:
            return t
cnt = Counter()
for r in rows:
    if r["kind"] != "deviate":
        continue
    s = r["scores"].get(r["move"])
    if not s:
        continue
    cnt[(bucket(s["own_hp"]), "swap" in r)] += 1
for t in (0.005, 0.02, 0.05, 0.1, 0.25, 1.01):
    print(f"  own_hp<{t}: kept {cnt[(t, False)]} swapped {cnt[(t, True)]}")
for r in rows:
    if "swap" in r:
        s = r["scores"].get(r["move"]) or r["over"].get(r["move"]) or {}
        print(r["kind"], r["move"], "->", r["swap"], "own", s.get("own_hp"), "vloss", s.get("vloss"), "fi_p", r.get("fi_p"), "cw", r.get("cw"))
