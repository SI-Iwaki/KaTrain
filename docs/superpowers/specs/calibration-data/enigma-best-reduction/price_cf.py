"""接戦の損の重み（close_cost_weight）が同じ局面で判断を変えたかを、自己対局の戦略ログから再計算する（KataGo 不要）。

`Close price: cost_weight a -> b` の出た手番について、Score 行の net を元の重み a で計算し直し
（net_a = net_b − (a − b)·max(0, vloss)）、ΔE 床（ログの dropped をそのまま使う）と局所性の同点帯つき選択
（enigma9_choose_local と同じ規則）を両方の重みで当てて比べる。
使い方: python price_cf.py <selfplay の出力ディレクトリ> [--arm P] [--slack 0.3] [--stddev 1.0]
"""
import argparse
import glob
import os
import re
from collections import Counter

ap = argparse.ArgumentParser()
ap.add_argument("run_dir")
ap.add_argument("--arm", default="P")
ap.add_argument("--slack", type=float, default=0.3)
ap.add_argument("--stddev", type=float, default=1.0)
ap.add_argument("--margin", type=float, default=0.0)
args = ap.parse_args()

score_re = re.compile(r"Score (\S+): vloss=(-?[\d.]+) .* E=(-?[\d.]+) .*find_hp=([\d.]+) own_hp=([\d.]+).* prox=([\d.]+) .*net=(-?[\d.]+)")
price_re = re.compile(r"Close price: cost_weight ([\d.]+) -> ([\d.]+)")


def choose(scored, best, margin, slack, stddev):
    b = next((c for c in scored if c["gtp"] == best), None)
    ch = [c for c in scored if c["gtp"] != best]
    if b is None or not ch:
        return None
    top = max(ch, key=lambda c: (c["net"], -c["v"]))
    if slack > 0 and stddev > 0:
        band = [c for c in ch if c["net"] >= top["net"] - slack]
        pick = max(band, key=lambda c: (c["prox"], c["net"], -c["v"]))
    else:
        pick = top
    return pick["gtp"] if pick["net"] >= b["net"] + margin else None


res = Counter()
games = 0
for f in sorted(glob.glob(os.path.join(args.run_dir, "logs", f"{args.arm}_*.log"))):
    games += 1
    block = []
    for ln in open(f, encoding="utf-8", errors="replace"):
        m = re.match(r"\[\w+Strategy\] (.*)", ln.rstrip("\n"))
        if not m:
            continue
        body = m.group(1)
        if body.startswith("Waiting for regular analysis"):
            block = []
        block.append(body)
        if body.startswith("Waiting for regular analysis") or not any(price_re.search(b) for b in block):
            continue
        if not ("Best move wins" in body or re.match(r"(Deviate|Near|Gamble|Underdog|Overdraft): played", body)
                or re.search(r"Pool: .*admissible=0\b", body)):
            continue
        pm = next(price_re.search(b) for b in block if price_re.search(b))
        if re.search(r"Pool: .*admissible=0\b", body):
            res["pool empty (price irrelevant)"] += 1
            continue
        pmv = re.match(r"(?:Deviate|Near|Gamble|Underdog|Overdraft): played (\S+)", body)
        a, p = float(pm.group(1)), float(pm.group(2))
        scores = []
        for b in block:
            sm = score_re.match(b)
            if sm:
                scores.append(dict(gtp=sm.group(1), v=float(sm.group(2)), e=float(sm.group(3)), prox=float(sm.group(6)), net=float(sm.group(7))))
        if not scores:
            continue
        best = scores[0]["gtp"]  # probe_items は最善手が先頭
        dropped = {re.match(r"DeltaE filter: dropped (\S+)", b).group(1) for b in block if b.startswith("DeltaE filter: dropped")}
        kept = [c for c in scores if c["gtp"] not in dropped]
        orig = [dict(c, net=c["net"] - (a - p) * max(0.0, c["v"])) for c in kept]
        with_price = choose(kept, best, args.margin, args.slack, args.stddev)
        without = choose(orig, best, args.margin, args.slack, args.stddev)
        res["turns"] += 1
        played = pmv.group(1) if pmv else None
        if with_price != played:
            res["CHECK: replay != played"] += 1
        if with_price == without:
            res["same"] += 1
        elif without is None:
            res["best->deviate"] += 1
        elif with_price is None:
            res["deviate->best"] += 1
        else:
            res["deviate->other deviate"] += 1
        if all(c["gtp"] in dropped for c in scores if c["gtp"] != best) and len(scores) > 1:
            res["all challengers dropped by floor"] += 1
        if len(scores) == 1:
            res["no challenger scored"] += 1
print(f"arm {args.arm}: games {games}")
for k, v in res.items():
    print(f"  {k:34s} {v:4d}  /game {v / max(1, games):.2f}")
