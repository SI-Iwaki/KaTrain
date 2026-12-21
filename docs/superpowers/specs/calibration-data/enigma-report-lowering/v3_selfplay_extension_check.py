"""難解＋第3世代 Task C: 自己対局で延長区間（序盤の劣勢・劣勢演出の罠を設定の手数の後も続ける区間）が何で開いていたかと、
リードを手放すまでの経路ごとの実損を数える（KataGo 不要）。

    python v3_selfplay_extension_check.py experiments/selfplay/<dir> [--until 110]

- 延長した手番（ログに "extended past" がある手番）の need_acc_drop（同じ手番の `Report:` 行）を、勝った局と負けた局に分けて数える。
- 戦略の depth（= moves.jsonl の depth - 1）が --until 以上の手番から、着手前のリード（AI 視点）が初めて −3 目を下回るまでの
  自分の実損を経路ごとに合計する（それより後の、負けた後に罠が大きく払う手番は除く）。標準出力は ASCII のみ。
"""

import argparse
import collections
import glob
import json
import os
import re

ROUTES = (("Report fallback: played", "fallback"), ("Terminal swap: played", "terminal"), ("Deficit swap: played", "swap"),
          ("Deficit: played", "deficit"), ("Underdog: played", "underdog"), ("Natural: played", "natural"),
          ("Near: played", "near"), ("Deviate: played", "trap"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dir")
    ap.add_argument("--until", type=int, default=110)
    a = ap.parse_args()
    games = {}
    for line in open(os.path.join(a.dir, "games.jsonl"), encoding="utf-8"):
        g = json.loads(line)
        games[(g["arm"], g["seed"])] = g
    mv = collections.defaultdict(list)
    for line in open(os.path.join(a.dir, "moves.jsonl"), encoding="utf-8"):
        r = json.loads(line)
        if r["is_ai"] and not r.get("trailing_pass"):
            mv[(r["arm"], r["seed"])].append(r)
    total = collections.Counter()
    for (arm, seed), g in sorted(games.items()):
        f = glob.glob(os.path.join(a.dir, "logs", f"{arm}_{seed}_*.log"))[0]
        segs, cur = [], []
        for line in open(f, encoding="utf-8", errors="replace"):
            cur.append(line)
            if "着手決定" in line:
                segs.append(cur)
                cur = []
        ai = sorted(mv[(arm, seed)], key=lambda r: r["depth"])
        ext = collections.Counter()
        loss, n = collections.defaultdict(float), collections.Counter()
        drop_at = None
        for seg, m in zip(segs, ai):
            rep = [x for x in seg if "Report: moves=" in x]
            nad = re.search(r"need_acc_drop=(True|False)", rep[-1]).group(1) if rep and "need_acc_drop=" in rep[-1] else "none"
            if any("extended past" in x for x in seg):
                ext[nad] += 1
                total[(g["result"], nad)] += 1
            if m["depth"] - 1 >= a.until and drop_at is None:
                if m["lead_before_ai"] < -3:
                    drop_at = m["depth"]
                else:
                    route = "best" if m["match"] else "other"
                    for line in seg:
                        hit = next((name for key, name in ROUTES if key in line), None)
                        if hit:
                            route = hit
                    loss[route] += max(0.0, m["points_lost"] or 0.0)
                    n[route] += 1
        lead0 = next((m["lead_before_ai"] for m in ai if m["depth"] - 1 >= a.until), None)
        print(f"{arm} {seed} {g['result']:4s} lead at {a.until}: {lead0 if lead0 is None else round(lead0, 1)} | extended turns "
              f"need_acc_drop {dict(ext)} | from {a.until} to first lead<-3 (move {drop_at}): "
              + ", ".join(f"{k} {v:.1f}/{n[k]}" for k, v in sorted(loss.items(), key=lambda kv: -kv[1])[:5]))
    print("extended turns by result and need_acc_drop:", dict(total))


if __name__ == "__main__":
    main()
