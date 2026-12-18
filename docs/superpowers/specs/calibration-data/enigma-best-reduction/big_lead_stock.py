"""リード T 目以上の勝勢で最善手と一致した手番が 1 局に何手あり、何手を替えられるかを数える（KataGo 不要・上限見積もり）。

第1部（自己対局の A アーム・ログ＋棋譜の KT）: リード帯ごとに、一致した手番を 序盤委譲／プール空／net 比べ に分け、
  visits>=10・着手後勝率 60% 以上・損が L 目以内の別の手があった手番を数える（人間らしさは見ていない＝上限）。
第2部（実戦ログ・盤面監視つき）: 一致した手番のうち、第一感が最善手と同じ（替える先が無い）／別の点で悪手でない（＝人間らしい手）／
  別の点だが悪手 を数え、Score 行があるものは検証済み損失も出す。
リポジトリのルートで実行: python big_lead_stock.py [--min-lead 10] <game_*.log> [...]
"""
import argparse
import os
import re
import statistics as st
from collections import Counter

os.environ["KIVY_NO_ARGS"] = "1"
ap = argparse.ArgumentParser()
ap.add_argument("--min-lead", type=float, default=10.0)
ap.add_argument("logs", nargs="*")
args = ap.parse_args()
HERE = os.path.dirname(os.path.abspath(__file__))
src = open(os.path.join(HERE, "pool_empty_why.py"), encoding="utf-8").read()
exec(src[: src.index("agree = Counter()")])

S = "experiments/selfplay/"
LIMS = (0.5, 1.0, 2.0, 3.0, 5.0)
tot, hit, turns, games, skipped, rate, sim = Counter(), Counter(), Counter(), 0, 0, [], {L: [] for L in LIMS}
for d in ("20261217_2201_bestred-13", "20261217_2335_cap3-price-13", "20261218_2148_natural-swap-13"):
    for fn in sorted(os.listdir(os.path.join(S + d, "logs"))):
        if not fn.startswith("A_"):
            continue
        stem = fn[:-4]
        color = stem.rsplit("_", 1)[1]
        bl = blocks_of(os.path.join(S + d, "logs", fn))
        nodes = decision_nodes(os.path.join(S + d, "sgf", stem + ".sgf"), color)
        if len(bl) != len(nodes):
            skipped += 1
            continue
        games += 1
        n = same = 0
        swap = Counter()
        for b, node in zip(bl, nodes):
            cands, lead, _wr = candidates(node, color)
            if cands is None:
                continue
            n += 1
            big = lead >= args.min_lead
            turns["big" if big else "small"] += 1
            if node.children[0].move.gtp() != node.candidate_moves[0]["move"]:
                continue
            same += 1
            k = "opening" if b["kind"] == "opening" else "other" if b["kind"] != "pool" else "pool empty" if b["adm"] == 0 else "best won net"
            k = ("big " if big else "small ") + k + (" (yose)" if b.get("yose") else "")
            tot[k] += 1
            ok = [c["loss"] for c in cands if c["visits"] >= 10 and (c["wr"] is None or c["wr"] >= 0.6)]
            for L in LIMS:
                h = any(x <= L for x in ok)
                hit[(k, L)] += h
                swap[L] += big and h
        rate.append(100 * same / n)
        for L in LIMS:
            sim[L].append(100 * (same - swap[L]) / n)
print(f"[1] selfplay 13x13 arm A: games {games} (skipped {skipped}); AI turns/game lead>={args.min_lead:g}: {turns['big'] / games:.1f}, below: {turns['small'] / games:.1f}")
for k in sorted(tot):
    print(f"  {k:28s} matched {tot[k] / games:5.2f} | " + "  ".join(f"<={L:g}: {hit[(k, L)] / games:.2f}" for L in LIMS))
print(f"  match rate now {st.mean(rate):.1f}% | if EVERY such big-lead turn were swapped (no humanPolicy check): " + "  ".join(f"<={L:g}: {st.mean(sim[L]):.1f}%" for L in LIMS))

cand_re = re.compile(r"盤面監視: (\S+) の候補 最善 ([^・\s]+)・第一感 ([^・\s]+)(?:・人間らしい手 ([^・\s]+))?")
solo_re = re.compile(r"盤面監視: (\S+) の難易度 (\S+?)（第一感 (\S+) (\d+)%・他に候補なし）")
score_re = re.compile(r"Score (\S+): vloss=(-?[\d.]+) .*? E=(-?[\d.]+) .*?find_hp=([\d.]+) own_hp=([\d.]+)")
lead_re = re.compile(r"(?:Spend|Endgame budget): lead[=~](-?[\d.]+)")
res, ng, sizes, samples = {}, Counter(), {}, {}
for path in args.logs:
    block, size, got = [], None, set()
    for ln in open(path, encoding="utf-8", errors="replace"):
        ln = ln.rstrip("\n")
        m = re.match(r"\[Enigma(\d+)Plus\w*\] (.*)", ln)
        if m:
            if m.group(2).startswith("Waiting for regular analysis"):
                block, size = [], m.group(1)
            block.append(m.group(2))
            continue
        c, s1 = cand_re.search(ln), solo_re.search(ln)
        if size is None or not (c or s1) or not block:
            continue
        txt = "\n".join(block)
        block = []
        got.add(size)
        r = res.setdefault(size, Counter())
        lm = lead_re.search(txt)
        r["turns shown"] += 1
        if lm is None:
            r["(no lead in log: opening handoff etc.)"] += 1
            continue
        if float(lm.group(1)) < args.min_lead:
            continue
        r["big lead turns"] += 1
        if s1:
            played, best, inst, human = s1.group(1), s1.group(3), s1.group(3), s1.group(3)
        else:
            played, best, inst, human = c.groups()
        if played != best:
            continue
        r["big lead, best played"] += 1
        empty = bool(re.search(r"Pool: .*admissible=0\b", txt))
        if inst == best:
            r["  instinct == best (nothing to swap to)"] += 1
            r["    of these pool empty"] += empty
            continue
        good = human is None or human == inst
        r["  instinct differs, " + ("not a blunder" if good else "but it is a blunder")] += 1
        sc = {x[0]: x for x in score_re.findall(txt)}
        if good:
            v = float(sc[inst][1]) if inst in sc else None
            r["    pool empty (over the loss cap)" if empty else "    scored within cap" if v is not None else "    not probed / dropped"] += 1
            if v is not None:
                samples.setdefault(size, []).append((v, float(sc[inst][2]), float(sc[best][2]) if best in sc else float("nan")))
    for s in got:
        ng[s] += 1
print("[2] real games with board watch")
for s in sorted(res, key=int):
    print(f"  {s}x{s}: games {ng[s]}")
    for k, v in res[s].items():
        print(f"    {k:46s} {v:4d}  /game {v / ng[s]:.2f}")
    x = samples.get(s)
    if x:
        print(f"    scored instinct: own loss median {st.median(a for a, _, _ in x):.2f}, <=1: {sum(a <= 1 for a, _, _ in x)}/{len(x)}, <=3: {sum(a <= 3 for a, _, _ in x)}/{len(x)}; E instinct {st.mean(b for _, b, _ in x):.2f} vs best {st.mean(c for _, _, c in x if c == c):.2f}")

# 第3部: net 比べで最善手が勝った手番（中盤・ヨセ）の Score 行から、humanPolicy も見て替えられる手番を数える（プローブ済みの手だけ＝下限寄り）
def score_blocks(path, tag):
    cur = None
    for ln in open(path, encoding="utf-8", errors="replace"):
        m = re.match(r".*?\[(?:VeilOpen)?Enigma(\d+)Plus\w*\] (.*)", ln.rstrip("\n"))
        if not m or (tag and m.group(1) != tag):
            continue
        if m.group(2).startswith("Waiting for regular analysis"):
            if cur:
                yield cur
            cur = []
        if cur is not None:
            cur.append(m.group(2))
    if cur:
        yield cur


groups = {"selfplay 13x13 A": [(os.path.join(S + d, "logs", f), "13") for d in ("20261217_2201_bestred-13", "20261217_2335_cap3-price-13", "20261218_2148_natural-swap-13") for f in os.listdir(os.path.join(S + d, "logs")) if f.startswith("A_")]}
for tag in ("13", "19"):
    fs = [(p, tag) for p in args.logs if any(True for _ in score_blocks(p, tag))]
    if fs:
        groups[f"real {tag}x{tag}"] = fs
print("[3] best won the net race: turns/game with a scored natural alternative")
for name, files in groups.items():
    c, trap, n_turn, n_best = Counter(), 0, 0, 0
    for path, tag in files:
        for b in score_blocks(path, tag):
            txt = "\n".join(b)
            lm = lead_re.search(txt)
            if "Best move wins" not in txt or lm is None or float(lm.group(1)) < args.min_lead:
                continue
            sc = [(g, float(v), float(e), float(f), float(h)) for g, v, e, f, h in score_re.findall(txt)]
            n_best += 1
            if not sc:
                continue
            trap += sc[0][2] >= 0.5
            for hp in (0.05, 0.10, 0.20):
                for L in (0.5, 1.0, 2.0, 3.0):
                    alt = [a for a in sc[1:] if a[4] >= hp and a[1] <= L]
                    c[(hp, L)] += bool(alt)
                    c[(hp, L, "plain")] += bool(alt) and sc[0][2] < 0.5
    g = len(files)
    print(f"  {name}: games {g}, lead>={args.min_lead:g} best-won turns {n_best / g:.2f}/game (best itself a trap E>=0.5: {trap / g:.2f})")
    for hp in (0.05, 0.10, 0.20):
        print(f"    hp>={hp:.0%}: " + "  ".join(f"<={L:g}: {c[(hp, L)] / g:.2f} (best not a trap {c[(hp, L, 'plain')] / g:.2f})" for L in (0.5, 1.0, 2.0, 3.0)))
