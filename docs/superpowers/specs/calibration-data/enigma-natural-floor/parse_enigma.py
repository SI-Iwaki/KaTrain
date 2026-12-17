"""難解＋のログから着手ごとの判断を抜き出す（KataGo 不要）。"""
import sys, re, json

SCORE = re.compile(r"\] Score (\S+): vloss=(-?[\d.]+) \(raw (-?[\d.]+)\) wr=([\d.]+|n/a)%? E=([\d.]+) cov=([\d.]+) find_hp=([\d.]+) own_hp=([\d.]+) \(w_own=([\d.]+)\) prox=([\d.]+) reply=(\S+) net=(-?[\d.]+)")
OVER = re.compile(r"\] Over (\S+): vloss=(-?[\d.]+) \(raw (-?[\d.]+)\) la=([+-][\d.]+) wr=([\d.]+|n/a)%? E=([\d.]+) Ef=([\d.]+) p_fooled=(\d+)% find_hp=([\d.]+)")
TURN = re.compile(r"\"priority\": 100\d, \"analyzeTurns\": \[(\d+)\]")

def parse(path):
    lines = open(path, encoding="utf-8", errors="replace").read().splitlines()
    out = []
    cur = None
    depth = None
    strat = None
    for i, l in enumerate(lines):
        m = TURN.search(l)
        if m:
            depth = int(m.group(1))
        if "Generating move using" in l:
            strat = l.split("using ")[1].split()[0]
            cur = {"file": path.split("/")[-1], "line": i, "depth": depth, "strategy": strat, "scores": {}, "over": {}, "kind": None}
            continue
        if cur is None:
            continue
        if "Strategy] Spend:" in l:
            m = re.search(r"lead=(-?[\d.]+) budget=(-?[\d.]+) cap=([\d.]+) cost_weight=([\d.]+)", l)
            cur["lead"] = float(m.group(1)); cur["cw"] = float(m.group(4)); cur["cap"] = float(m.group(3))
        elif "Strategy] Pool:" in l:
            m = re.search(r"cap=([\d.]+)", l); cur.setdefault("cap", float(m.group(1)))
        elif "Endgame budget: lead=" in l:
            m = re.search(r"lead=(-?[\d.]+)", l); cur["lead"] = float(m.group(1))
        elif "Underdog: window" in l:
            m = re.search(r"lead=(-?[\d.]+)", l); cur["lead"] = float(m.group(1))
        elif "Strategy] Score " in l:
            m = SCORE.search(l)
            if m:
                g = m.group(1)
                cur["scores"][g] = dict(vloss=float(m.group(2)), raw=float(m.group(3)), E=float(m.group(5)), find=float(m.group(7)), own_hp=float(m.group(8)), prox=float(m.group(10)), net=float(m.group(12)))
                if "best" not in cur:
                    cur["best"] = g
        elif "Strategy] Over " in l:
            m = OVER.search(l)
            if m:
                cur["over"][m.group(1)] = dict(vloss=float(m.group(2)), la=float(m.group(4)), E=float(m.group(6)), find=float(m.group(9)))
        elif "Deviate: played" in l:
            cur["kind"] = "deviate"
        elif "Underdog: played" in l:
            cur["kind"] = "underdog"
        elif "Overdraft: played" in l:
            cur["kind"] = "overdraft"
        elif "Gamble: played" in l:
            cur["kind"] = "gamble"
        elif "Opening handoff" in l:
            cur["kind"] = "opening"
        elif l.startswith("Move generation complete:"):
            m = re.match(r"Move generation complete: (\S+) -- (.*)", l)
            cur["move"] = m.group(1)
            if cur["kind"] is None:
                cur["kind"] = "best"
            mm = re.search(r"instead of (\S+?)[.;]", m.group(2))
            if mm:
                cur["best"] = mm.group(1)
        elif l.startswith("盤面監視: ") and "の難易度" in l and cur.get("move"):
            m = re.search(r"第一感 (\S+) (\d+)%", l)
            if m:
                cur["fi"] = m.group(1); cur["fi_p"] = int(m.group(2)) / 100
            cur["difficulty"] = l
        elif l.startswith("盤面監視: ") and "の候補" in l and cur.get("move"):
            m = re.search(r"最善 (\S+)・第一感 (\S+)・人間らしい手 (\S+)", l)
            if m:
                cur["roles"] = m.groups()
        elif "に差し替えました" in l and cur.get("move"):
            m = re.search(r"打たれた (\S+) に差し替えました（KaTrain の決定手は (\S+)）", l)
            if m and m.group(2) == cur["move"]:
                cur["swap"] = m.group(1)
        elif "board_watch: 相手の着手" in l and cur.get("move"):
            out.append(cur); cur = None
    if cur and cur.get("move"):
        out.append(cur)
    return out

if __name__ == "__main__":
    rows = []
    for p in sys.argv[1:]:
        rows += parse(p)
    json.dump(rows, sys.stdout, ensure_ascii=False)
