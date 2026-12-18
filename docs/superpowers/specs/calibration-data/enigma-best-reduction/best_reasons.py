import re, sys
from collections import Counter, defaultdict
cand_re = re.compile(r"盤面監視: (\S+) の候補 最善 ([^・\s]+)")
tag_re = re.compile(r"^\[(Enigma(\d+)Plus\w*)\] ")
score_re = re.compile(r"^Score (\S+): vloss=(-?[\d.]+).* E=(-?[\d.]+) .*find_hp=([\d.]+) own_hp=([\d.]+).* net=(-?[\d.]+)")
de_drop_re = re.compile(r"^DeltaE filter: dropped (\S+) ")
agg = defaultdict(Counter)
games = Counter()
for path in sys.argv[1:]:
    lines = open(path, encoding="utf-8", errors="replace").read().splitlines()
    block, size = [], None
    for ln in lines:
        m = tag_re.match(ln)
        if m:
            size = m.group(2)
            body = ln[m.end():]
            if body.startswith("Waiting for regular analysis"):
                block = []
            block.append(body)
            continue
        c = cand_re.search(ln)
        if not c or not block:
            continue
        played, best = c.groups()
        A = agg[size]
        A["ai_moves"] += 1
        if played != best:
            block = []; continue
        A["best"] += 1
        text = "\n".join(block)
        if any(b.startswith("Opening handoff") for b in block): A["opening"] += 1
        elif any(b.startswith("Terminal:") for b in block): A["terminal"] += 1
        elif any(re.match(r"Endgame budget: .*cap=(-?[\d.]+)", b) and float(re.match(r"Endgame budget: .*cap=(-?[\d.]+)", b).group(1)) <= 0.05 for b in block): A["yose_secure"] += 1
        elif "Best move wins the confusion race" in text:
            A["race"] += 1
            scores, dropped = {}, set()
            for b in block:
                m = score_re.match(b)
                if m: scores[m.group(1)] = dict(v=float(m.group(2)), e=float(m.group(3)), f=float(m.group(4)), o=float(m.group(5)), n=float(m.group(6)))
                m = de_drop_re.match(b)
                if m: dropped.add(m.group(1))
            hpdrop = sum(1 for b in block if re.match(r"Drop \S+: own hp", b))
            if best not in scores:
                A["race_nobest"] += 1; block = []; continue
            B = scores[best]
            ch = {g: s for g, s in scores.items() if g != best}
            kept = {g: s for g, s in ch.items() if g not in dropped}
            if not ch:
                A["race_no_scored"] += 1
                if hpdrop: A["race_no_scored_hpfloor"] += 1
            elif not kept:
                A["race_all_de_dropped"] += 1
            if ch and max(s["n"] for s in ch.values()) > B["n"]:
                A["gap_all_neg"] += 1
            if kept and max(s["n"] for s in kept.values()) > B["n"]:
                A["gap_kept_neg"] += 1
            for th in (0.3, 0.5, 1.0):
                near = [s for s in kept.values() if s["n"] >= B["n"] - th]
                if near: A[f"near{th}"] += 1
                if any(s["e"] >= B["e"] and s["f"] <= B["f"] for s in near): A[f"near{th}_noeasier"] += 1
                if any(s["e"] >= B["e"] and s["f"] <= B["f"] and s["v"] <= 0.3 for s in near): A[f"near{th}_noeasier_free"] += 1
        elif re.search(r"Pool: .*admissible=0\b", text) or "no admissible deviation" in text:
            A["no_pool"] += 1
        else:
            A["other"] += 1
        block = []
    games[size] += 1
for size in sorted(agg):
    A = agg[size]; g = games[size]
    print(f"== {size}路 games={g}")
    for k in ["ai_moves","best","opening","no_pool","yose_secure","terminal","race","race_no_scored","race_no_scored_hpfloor","race_all_de_dropped","gap_all_neg","gap_kept_neg","near0.3","near0.3_noeasier","near0.3_noeasier_free","near0.5","near0.5_noeasier","near0.5_noeasier_free","near1.0","near1.0_noeasier","near1.0_noeasier_free","race_nobest","other"]:
        print(f"   {k:28s} {A[k]:4d}  /game {A[k]/g:5.1f}")
