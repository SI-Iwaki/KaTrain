"""難解＋の対局ログから、1手ごとの所要時間の内訳と「読んだ後に自然さの床で捨てた候補」の数を集計する。

使い方: python turn_breakdown.py <game_*.log> ...   （spec 2026-12-20-enigma-floor-first-design.md）
出力は ASCII（cp932 の端末で落ちないように）。
"""
import re
import statistics as st
import sys

DECIDE = re.compile(r"着手決定に ([\d.]+) 秒")
QUERY = re.compile(r"^\[([\d.]+)\]\[QUERY:\d+\]\[done\] KataGo analysis received: \d+ candidate moves, (\d+) visits")
SCORE = re.compile(r"\] (Score|Over|Drop) ([A-T]\d+): (own hp)?")
KIND = re.compile(r"盤面監視: (\S+) の難易度 (明らか|普通|難解)（(?:9段の期待損失 ([\d.]+)目・)?第一感 (\S+) (\d+)%(?:・(?:次善 -([\d.]+)目|他に候補なし))?")
ROLES = re.compile(r"盤面監視: (\S+) の候補 最善 (\S+?)・第一感 (\S+?)・")


def turns(path):
    start = re.compile(r"^Initializing Enigma(\d+)Plus")
    cur = None
    for line in open(path, encoding="utf-8", errors="replace"):
        m = start.match(line)
        if m:
            if cur:
                yield cur
            cur = {"size": int(m.group(1)), "lines": [], "file": path}
        if cur is not None:
            cur["lines"].append(line)
    if cur:
        yield cur


def parse(turn):
    out = {"file": turn["file"], "size": turn["size"], "scored": 0, "floored": 0, "dropped": 0, "probe": 0.0,
           "kind": None, "why": None, "t": None, "handoff": False, "raws": []}
    decided = False
    for line in turn["lines"]:
        if not decided:
            m = QUERY.match(line)
            if m and 495 <= int(m.group(2)) <= 560:
                out["probe"] = max(out["probe"], float(m.group(1)))
            m = SCORE.search(line)
            if m:
                if m.group(3):
                    out["floored"] += 1
                elif m.group(1) == "Drop":
                    out["dropped"] += 1
                else:
                    out["scored"] += 1
            if "Opening handoff" in line:
                out["handoff"] = True
            for word in ("Deviate: played", "Gamble: played", "Underdog: played", "Overdraft: played",
                         "Deficit: played", "Deficit swap: played", "Natural: played", "Near: played"):
                if word in line:
                    out["why"] = word.split(":")[0]
                    out["detail"] = line.strip()[:230]
            m = DECIDE.search(line)
            if m:
                out["t"] = float(m.group(1))
                decided = True
        else:
            m = KIND.search(line)
            if m and out["kind"] is None:
                out.update(move=m.group(1), kind={"明らか": "green", "普通": "normal", "難解": "red"}[m.group(2)],
                           e=float(m.group(3) or 0), top=m.group(4), top_hp=int(m.group(5)) / 100)
            m = ROLES.search(line)
            if m and "best" not in out:
                out["best"], out["instinct"] = m.group(2), m.group(3)
    return out


def q(xs):
    xs = sorted(xs)
    return "n=%d med=%.2f p90=%.2f max=%.2f" % (len(xs), st.median(xs), xs[int(len(xs) * 0.9)], xs[-1]) if xs else "n=0"


def main(paths):
    rows = [parse(t) for p in paths for t in turns(p)]
    rows = [r for r in rows if r["t"] is not None and not r["handoff"]]
    for size in (13, 19):
        for kind in ("green", "normal", "red"):
            sel = [r for r in rows if r["size"] == size and r["kind"] == kind]
            if not sel:
                continue
            probed = [r for r in sel if r["scored"] + r["floored"] + r["dropped"]]
            tot = sum(r["scored"] + r["floored"] + r["dropped"] for r in probed)
            print(f"{size} {kind}: decide {q([r['t'] for r in sel])} | probed turns {len(probed)} "
                  f"child {q([r['probe'] for r in probed])} | probes {tot} floored {sum(r['floored'] for r in probed)}")
            slow = [r for r in sel if r["t"] >= 2.0]
            print(f"   >=2.0s: {len(slow)}; probes/turn {sum(r['scored']+r['floored']+r['dropped'] for r in slow)/max(1,len(slow)):.1f} "
                  f"floored/turn {sum(r['floored'] for r in slow)/max(1,len(slow)):.1f}")
        sure = [r for r in rows if r["size"] == size and r.get("best") and r["best"] == r.get("instinct")
                and r.get("top_hp", 0) >= 0.8 and r["kind"] in ("green", "normal")]
        dev = [r for r in sure if r["move"] != r["best"]]
        print(f"{size} best==instinct hp>=80% not red: {len(sure)}, deviated {len(dev)}")
        for r in dev[:40]:
            print("   ", r["top_hp"], r["why"], (r.get("detail") or "").encode("ascii", "replace").decode()[24:200])


if __name__ == "__main__":
    main(sys.argv[1:])
