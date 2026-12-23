"""囲碁クエスト13路の棋譜の読み込み（名前は外へ出さない・人は番号で扱う）。座標は (x,y) y=0 が上。"""
import json, itertools, os, subprocess, threading
from pathlib import Path

D = Path(__file__).parent / "quest"
N, COLS = 13, "ABCDEFGHJKLMN"
K = r"C:\Users\iwaki\.katrain"


def gtp(p):
    return "pass" if p is None else COLS[p[0]] + str(N - p[1])


def games():
    seen = set()
    for l in open(D / "games.jsonl", encoding="utf-8"):
        try:
            b = json.loads(l)["body"]
        except ValueError:
            continue
        pos = b["position"]
        if b["id"] in seen or b.get("gtype") != "go13" or pos.get("size") != N or len(b["players"]) != 2:
            continue
        seen.add(b["id"])
        mv, t, res, ok = [], [], None, True
        for m in pos["moves"]:
            if "m" in m:
                c, s = m["m"][0], m["m"][2:-1]
                if c != "BW"[len(mv) % 2]:
                    ok = False
                    break
                mv.append(None if len(s) != 2 or s == "tt" else (ord(s[0]) - 97, ord(s[1]) - 97))
                t.append(m.get("t", 0) / 1000)
            if "s" in m:
                res = m["s"]
        if not ok or len(mv) < 20 or res is None or "startPos" in pos:
            continue
        w = None
        if res.startswith("SCORE:"):
            v = float(res[6:])
            w = "B" if v > 0 else "W" if v < 0 else "D"
        elif res.startswith("LOSE:"):
            w = "W" if len(mv) % 2 == 0 else "B"
        P = b["players"]
        yield dict(gid=b["id"], moves=mv, times=t, win=w, res=res, R=[p.get("oldR") or 0 for p in P], newR=[p.get("newR") for p in P],
                   attrs=b.get("attrs") or [], created=b["created"], ids=[str(p["id"]).lower() for p in P], tcb=b.get("tcb"), tci=b.get("tci"))


class KG:
    """自分が起動した KataGo 1 個へのまとめ問い合わせ。値は黒視点。"""

    def __init__(s, human=True, threads=48):
        cfg = str(Path(__file__).resolve().parents[3] / "katrain/KataGo/analysis_config.cfg")
        cmd = [K + r"\katago-v1.18.2-cuda\katago.exe", "analysis", "-config", cfg, "-model", K + r"\b10c384h6nbttflrs.bin.gz",
               "-override-config", f"numAnalysisThreads={threads},numSearchThreads=2,reportAnalysisWinratesAs=BLACK,maxBoardXSizeForNNBuffer=13,maxBoardYSizeForNNBuffer=13,homeDataDir={K}"]
        if human:
            cmd += ["-human-model", K + r"\b18c384nbt-humanv0.bin.gz"]
        s.p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=open("kg.stderr.txt", "w"), text=True, encoding="utf-8", bufsize=1)
        s.c, s.ev, s.out, s.lock = itertools.count(), {}, {}, threading.Lock()
        threading.Thread(target=s._rd, daemon=True).start()

    def _rd(s):
        for l in s.p.stdout:
            try:
                d = json.loads(l)
            except ValueError:
                continue
            if "warning" in d and "rootInfo" not in d:
                continue
            if d.get("id") in s.ev:
                s.out[d["id"]] = d
                s.ev[d["id"]].set()
        for e in list(s.ev.values()):
            e.set()

    def send(s, moves, visits, profile=None, komi=7.0, **ov):
        i = str(next(s.c))
        s.ev[i] = threading.Event()
        q = dict(id=i, moves=moves, rules="chinese", komi=komi, boardXSize=N, boardYSize=N, maxVisits=visits, includePolicy=profile is not None)
        o = dict(ov)
        if profile:
            o.update(humanSLProfile=profile, ignorePreRootHistory=False)
        if o:
            q["overrideSettings"] = o
        with s.lock:
            s.p.stdin.write(json.dumps(q) + "\n")
            s.p.stdin.flush()
        return i

    def get(s, i):
        s.ev[i].wait()
        d = s.out.pop(i, None)
        s.ev.pop(i, None)
        if d is None or "error" in d:
            raise RuntimeError(str(d)[:300])
        return d

    def close(s):
        s.p.stdin.close()
        s.p.wait(60)


def mvs(seq):
    return [["BW"[k % 2], gtp(p)] for k, p in enumerate(seq)]
