import json, sys, statistics as st
rows = json.load(open(sys.argv[1], encoding="utf-8"))
by = {}
for r in rows:
    if r["depth"] is not None:
        by[(r["file"], r["depth"])] = r
groups = {}
for r in rows:
    if r["depth"] is None or "lead" not in r or "swap" in r:
        continue
    nxt = by.get((r["file"], r["depth"] + 2))
    if not nxt or "lead" not in nxt:
        continue
    if r["kind"] == "best":
        s = r["scores"].get(r["move"])
        vloss = 0.0
    elif r["kind"] in ("deviate", "gamble"):
        s = r["scores"].get(r["move"])
        if not s:
            continue
        vloss = s["vloss"]
    else:
        s = r["over"].get(r["move"]) or r["scores"].get(r["move"])
        if not s:
            continue
        vloss = s["vloss"]
    if s is None:
        continue
    real = nxt["lead"] - r["lead"] + vloss
    oh = s.get("own_hp")
    if r["kind"] == "best":
        key = "best"
    elif oh is None:
        key = r["kind"] + ":hp?"
    else:
        b = "<0.005" if oh < 0.005 else "<0.02" if oh < 0.02 else "<0.05" if oh < 0.05 else "<0.25" if oh < 0.25 else ">=0.25"
        key = f"dev hp{b}"
    groups.setdefault(key, []).append((s["E"], real, vloss, r["lead"]))
for k in sorted(groups):
    g = groups[k]
    E = [x[0] for x in g]; R = [x[1] for x in g]; V = [x[2] for x in g]
    se = st.pstdev(R) / len(R) ** 0.5 if len(R) > 1 else 0
    print(f"{k:14s} n={len(g):3d} E={st.mean(E):5.2f} realized={st.mean(R):5.2f}±{se:4.2f} median={st.median(R):5.2f} vloss={st.mean(V):5.2f} gain={st.mean(R)-st.mean(V):+5.2f}")
