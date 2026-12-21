"""難解＋第3世代 Task C: 自己対局のログから、経路ごとの手の質（find_hp / own_hp / 損 / E）と延長区間の発動を集計する（KataGo 不要）。

    python v3_selfplay_quality.py experiments/selfplay/<OLD dir> experiments/selfplay/<NEW dir> [--until 50]

戦略ログ（logs/<arm>_<seed>_<color>.log）を「着手決定」の行で手番ごとに区切り、moves.jsonl の AI の手番（depth 順）と対にする。
手番の中の `<経路>: played` の行から find_hp / own_hp / vloss / E を読む（Report fallback / Deficit / Underdog / Natural / Near /
Deviate / Deficit swap / Terminal swap）。延長区間 = 戦略の depth（= moves.jsonl の depth - 1。moves.jsonl は 1 始まりの手数）
>= --until（序盤の劣勢と劣勢演出の罠の設定の手数）。実損は moves.jsonl の points_lost（本物の解析）。
加えて、着手前のリード（AI 視点）の帯ごとの経路別の手番数と実損の合計、負けた局のリードの推移と 50 手以降の大きい実損を出す。
標準出力は ASCII のみ。
"""

import argparse
import collections
import glob
import json
import os
import re
import statistics as st

ROUTES = (
    ("Report fallback: played", "fallback"),
    ("Terminal swap: played", "terminal"),
    ("Deficit swap: played", "swap"),
    ("Deficit: played", "deficit"),
    ("Underdog: played", "underdog"),
    ("Natural: played", "natural"),
    ("Near: played", "near"),
    ("Deviate: played", "trap"),
)
NUM = {k: re.compile(rf"{k}=(-?[0-9.]+)") for k in ("find_hp", "own_hp", "vloss", "E")}


def parse(line):
    out = {}
    for k, rx in NUM.items():
        m = rx.search(line)
        if m:
            out[k] = float(m.group(1))
    return out


def load(d, until, only_arm=None):
    moves = collections.defaultdict(list)
    trailing = collections.Counter()  # 終局のパス（AI の手番だが集計から外す。ログの「着手決定」には入る＝末尾の区切り）
    for line in open(os.path.join(d, "moves.jsonl"), encoding="utf-8"):
        r = json.loads(line)
        if r.get("is_ai") and r.get("trailing_pass"):
            trailing[(r["arm"], r["seed"])] += 1
        elif r.get("is_ai"):
            moves[(r["arm"], r["seed"])].append(r)
    rows, mismatch = [], []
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
        ai = sorted(moves[(arm, seed)], key=lambda r: r["depth"])
        if len(segs) != len(ai) + trailing[(arm, seed)]:
            mismatch.append((os.path.basename(f), len(segs), len(ai)))
        for seg, mv in zip(segs, ai):
            route, vals = "best" if mv["match"] else "other", {}
            for line in seg:
                hit = next((name for key, name in ROUTES if key in line), None)
                if hit:
                    route, vals = hit, parse(line)
            ext = sum(1 for line in seg if "extended past" in line)
            rows.append({"seed": seed, "depth": mv["depth"], "route": route, "loss": mv["points_lost"] or 0.0,
                         "match": mv["match"], "ext": ext > 0, "late": mv["depth"] - 1 >= until,
                         "lead": mv["lead_before_ai"], **vals})
    return rows, mismatch


def report(name, rows, games):
    print(f"== {name}: AI turns {len(rows)}  games {games}")
    by = collections.defaultdict(list)
    for r in rows:
        by[r["route"]].append(r)
    print("  route       /game  late/game  find>=0.5 find>=0.7  hp<1%  hp<4%   find   own_hp  vloss     E   real loss")
    for route in ("deficit", "underdog", "fallback", "natural", "near", "trap", "swap", "terminal", "other", "best"):
        rs = by.get(route, [])
        if not rs:
            continue
        f = [r["find_hp"] for r in rs if "find_hp" in r]
        h = [r["own_hp"] for r in rs if "own_hp" in r]
        v = [r["vloss"] for r in rs if "vloss" in r]
        e = [r["E"] for r in rs if "E" in r]
        mean = lambda xs: f"{st.mean(xs):6.3f}" if xs else "     -"  # noqa: E731
        print(
            f"  {route:10s} {len(rs) / games:6.2f}  {sum(r['late'] for r in rs) / games:8.2f}  {sum(x >= 0.5 for x in f):9d} "
            f"{sum(x >= 0.7 for x in f):9d} {sum(x < 0.01 for x in h):6d} {sum(x < 0.04 for x in h):6d} {mean(f)} {mean(h)} "
            f"{mean(v)} {mean(e)}  {st.mean(r['loss'] for r in rs):6.2f}"
        )
    late = [r for r in rows if r["late"]]
    print(f"  turns at depth >= until: {len(late)}  with 'extended past' log {sum(r['ext'] for r in late)}  "
          f"top1 there {100 * sum(r['match'] for r in late) / max(1, len(late)):.1f}%  "
          f"(ext but not late: {sum(r['ext'] and not r['late'] for r in rows)} = 0 when the underdog and deficit windows "
          f"share --until; 19-ro local: underdog 100 / deficit 110)")
    print("  by lead before the AI move (AI view): turns / sum of real loss (pts) per route")
    for band, lo, hi in (("behind<-2", -1e9, -2), ("close-2..5", -2, 5), ("ahead>=5", 5, 1e9)):
        rs = [r for r in rows if r["lead"] is not None and lo <= r["lead"] < hi]
        agg = collections.defaultdict(lambda: [0, 0.0])
        for r in rs:
            agg[r["route"]][0] += 1
            agg[r["route"]][1] += max(0.0, r["loss"])
        tot = sum(v[1] for v in agg.values())
        items = sorted(agg.items(), key=lambda kv: -kv[1][1])[:6]
        print(f"    {band:11s} turns {len(rs):4d} loss {tot:5.0f} (/game {tot / games:5.1f}) : "
              + ", ".join(f"{k} {v[0]}/{v[1]:.0f}" for k, v in items))


def lost_games(d, rows, only_arm=None):
    games = {}
    for line in open(os.path.join(d, "games.jsonl"), encoding="utf-8"):
        g = json.loads(line)
        if only_arm is None or g["arm"] == only_arm:
            games[g["seed"]] = g
    by_seed = collections.defaultdict(list)
    for r in rows:
        by_seed[r["seed"]].append(r)
    lost = [s for s, g in sorted(games.items()) if g.get("result") == "loss"]
    print(f"  lost games {len(lost)}: lead before AI move at 30/50/70/90/110, first move behind < -3, top 3 own losses at move >= 50")
    for s in lost:
        rs = sorted(by_seed[s], key=lambda r: r["depth"])

        def lead_at(n):
            c = [r for r in rs if r["depth"] >= n]
            return f"{c[0]['lead']:+.1f}" if c else "-"

        first = next((r["depth"] for r in rs if r["lead"] is not None and r["lead"] < -3), None)
        big = sorted(((r["loss"], r["depth"], r["route"]) for r in rs if r["depth"] >= 50), reverse=True)[:3]
        g = games[s]
        print(f"    {s} {g.get('rank')} final {g.get('final_lead', 0):+.1f} | " + " ".join(lead_at(n) for n in (30, 50, 70, 90, 110))
              + f" | first<-3 at {first} | " + ", ".join(f"{x:.1f}@{dd} {rt}" for x, dd, rt in big))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dirs", nargs="+")
    ap.add_argument("--until", type=int, default=50)
    ap.add_argument("--arm", default=None, help="複数アームの実行ディレクトリでこのアームだけ（全ディレクトリに掛かる）")
    a = ap.parse_args()
    for d in a.dirs:
        rows, mismatch = load(d, a.until, a.arm)
        games = len({r["seed"] for r in rows}) or 1
        report(os.path.basename(d.rstrip("/")) + (f" [{a.arm}]" if a.arm else ""), rows, games)
        lost_games(d, rows, a.arm)
        if mismatch:
            print(f"  WARN log segments != AI moves + trailing passes in {len(mismatch)} files: {mismatch[:3]}")


if __name__ == "__main__":
    main()
