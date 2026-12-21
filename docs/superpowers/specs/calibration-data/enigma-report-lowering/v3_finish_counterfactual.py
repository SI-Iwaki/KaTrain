"""難解＋第3世代の仕上げパッチ（spec 2026-12-21-enigma-plus-v3-competitive-lowering-design.md §7）の直接の当たりを、
パッチ前の自己対局のログから数える（KataGo 不要・反実仮想ではなく「その手番の選択が変わる手」の数え上げ）。

    python v3_finish_counterfactual.py experiments/selfplay/<dir> --until 110 --deep-lead -8 --deep-cap 4 [--arm V3]

(1) 延長区間のブレーキ: 延長区間（ログに `Deficit: extended past move`）で打った序盤の劣勢（`Deficit: played ... lead L -> P`）
    のうち、L <= +1.5（新しい stop で止まる）か P < 0（新しい limit で外れる）の手。
(2) 大劣勢の cap 締め: 着手前のリード（moves.jsonl の lead_before_ai＝AI 視点）が --deep-lead 以下の手番で、序盤の劣勢・劣勢演出の罠
    以外の経路（通常の罠 Deviate・出口 Report fallback・自然な手の差し替えなど）が検証済み損 vloss > --deep-cap で打った手。
どちらも「その手番で別の手になる」だけで、その後の展開の変化は数えない。実損は moves.jsonl の points_lost。標準出力は ASCII のみ。
--phases UNTIL,YOSE を付けると、窓（戦略の depth < UNTIL）・延長区間（< YOSE）・それ以降の経路ごとの手数と実損、劣勢の手番の実損も出す
（パッチ後の実行に掛ければ、(1)(2) が 0 件＝規則どおりに止まっていることの検算になる）。
"""

import argparse
import collections
import glob
import json
import os
import re

PLAYED = re.compile(r"\] (Report fallback|Terminal swap|Deficit swap|Deficit|Underdog|Natural|Near|Deviate): played (\S+)")
VLOSS = re.compile(r"vloss=(-?[0-9.]+)")
DEFICIT = re.compile(r"Deficit: played \S+ \(\w+, lead (-?[0-9.]+) -> (-?[0-9.]+)")


def load(d, only_arm=None):
    moves = collections.defaultdict(list)
    for line in open(os.path.join(d, "moves.jsonl"), encoding="utf-8"):
        r = json.loads(line)
        if r.get("is_ai") and not r.get("trailing_pass"):
            moves[(r["arm"], r["seed"])].append(r)
    rows = []
    for f in sorted(glob.glob(os.path.join(d, "logs", "*.log"))):
        arm, seed, _color = os.path.basename(f)[:-4].rsplit("_", 2)
        seed = int(seed)
        if only_arm is not None and arm != only_arm:
            continue
        segs, cur = [], []
        for line in open(f, encoding="utf-8", errors="replace"):
            cur.append(line)
            if "着手決定" in line:
                segs.append(cur)
                cur = []
        for seg, mv in zip(segs, sorted(moves[(arm, seed)], key=lambda r: r["depth"])):
            route, vloss, dlead = None, None, None
            for line in seg:
                m = PLAYED.search(line)
                if m:
                    route = m.group(1)
                    v = VLOSS.search(line)
                    vloss = float(v.group(1)) if v else None
                    dm = DEFICIT.search(line)
                    dlead = (float(dm.group(1)), float(dm.group(2))) if dm else None
            rows.append({
                "seed": seed, "depth": mv["depth"], "route": route, "vloss": vloss, "dlead": dlead,
                "ext": any("Deficit: extended past move" in line for line in seg),
                "lead": mv["lead_before_ai"], "loss": mv["points_lost"] or 0.0,
            })
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("run_dir")
    ap.add_argument("--arm", default=None)
    ap.add_argument("--stop-lead", type=float, default=1.5)
    ap.add_argument("--floor", type=float, default=0.0)
    ap.add_argument("--deep-lead", type=float, required=True)
    ap.add_argument("--deep-cap", type=float, required=True)
    ap.add_argument("--phases", default=None, help="UNTIL,YOSE（戦略の depth。moves.jsonl の depth - 1）")
    a = ap.parse_args()
    rows = load(a.run_dir, a.arm)
    games = len({r["seed"] for r in rows})
    print(f"run {os.path.basename(a.run_dir.rstrip('/'))}  games {games}  ai turns {len(rows)}")

    ext_def = [r for r in rows if r["ext"] and r["route"] == "Deficit" and r["dlead"]]
    held = [r for r in ext_def if r["dlead"][0] <= a.stop_lead + 1e-9]
    floor = [r for r in ext_def if r["dlead"][0] > a.stop_lead + 1e-9 and r["dlead"][1] < a.floor - 1e-9]
    print(f"\n(1) extension-zone deficit moves: {len(ext_def)} (realized loss {sum(r['loss'] for r in ext_def):.1f})")
    print(f"    held by the new stop (lead <= +{a.stop_lead}): {len(held)} (realized loss {sum(r['loss'] for r in held):.1f})")
    print(f"    dropped by the new limit (answered lead < {a.floor}): {len(floor)} (realized loss {sum(r['loss'] for r in floor):.1f})")
    by_seed = collections.Counter(r["seed"] for r in held + floor)
    print(f"    per game: {dict(sorted(by_seed.items()))}")

    deep = [r for r in rows if r["lead"] is not None and r["lead"] <= a.deep_lead + 1e-9]
    over = [r for r in deep if r["route"] not in (None, "Deficit", "Underdog") and r["vloss"] is not None
            and r["vloss"] > a.deep_cap + 1e-9]
    routes = collections.Counter(r["route"] for r in over)
    print(f"\n(2) turns with lead <= {a.deep_lead}: {len(deep)} (realized loss {sum(r['loss'] for r in deep):.1f})")
    print(f"    moves with vloss > cap {a.deep_cap} (not deficit/underdog): {len(over)} "
          f"(vloss {sum(r['vloss'] for r in over):.1f}, over cap {sum(r['vloss'] - a.deep_cap for r in over):.1f}, "
          f"realized loss {sum(r['loss'] for r in over):.1f})  routes {dict(routes)}")
    dd = [r for r in deep if r["route"] == "Deficit"]
    print(f"    deficit moves in these turns (not capped by the patch): {len(dd)} "
          f"(realized loss {sum(r['loss'] for r in dd):.1f})")
    by_seed = collections.Counter(r["seed"] for r in over)
    print(f"    per game: {dict(sorted(by_seed.items()))}")

    if a.phases:
        until, yose = (int(x) for x in a.phases.split(","))
        cnt, loss = collections.Counter(), collections.Counter()
        for r in rows:
            d = r["depth"] - 1
            ph = "window" if d < until else ("extension" if d < yose else "after")
            key = (ph, r["route"] or "best/other")
            cnt[key] += 1
            loss[key] += r["loss"]
        print(f"\nroutes by phase (moves, realized loss): window < {until} <= extension < {yose} <= after")
        for ph in ("window", "extension", "after"):
            keys = sorted((k for k in cnt if k[0] == ph), key=lambda k: -cnt[k])
            print(f"  {ph}: " + ", ".join(f"{k[1]} {cnt[k]}/{loss[k]:.0f}" for k in keys))
        for thr in (-2.0, a.deep_lead):
            sel = [r for r in rows if r["lead"] is not None and r["lead"] < thr + (1e-9 if thr == a.deep_lead else 0)]
            big = sum(1 for r in sel if r["loss"] > a.deep_cap)
            op = "<=" if thr == a.deep_lead else "<"
            print(f"  turns lead {op} {thr}: {len(sel)} (realized loss {sum(r['loss'] for r in sel):.0f}, realized > {a.deep_cap}: {big})")


if __name__ == "__main__":
    main()
