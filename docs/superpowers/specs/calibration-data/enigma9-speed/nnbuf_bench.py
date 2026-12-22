"""KataGo を直接起動し、NN バッファの大きさごとに 9路の実クエリと同じ負荷の時間を測る。設定ファイルは触らない。"""
import json, os, subprocess, sys, threading, time, statistics as st
KD = os.path.expanduser("~/.katrain")
c = json.load(open(KD + "/config.json", encoding="utf-8"))["engine"]
CFG = "C:/Users/iwaki/Documents/katrain-1.17.1.1/katrain-1.17.1.1/katrain/KataGo/analysis_config.cfg"
class Eng:
    def __init__(self, extra):
        ov = "homeDataDir=" + KD + ("," + extra if extra else "")
        t = time.time()
        self.p = subprocess.Popen([c["katago"], "analysis", "-model", c["model"], "-human-model", c["humanlike_model"], "-config", CFG, "-override-config", ov],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.err = []
        self.ready = threading.Event()
        threading.Thread(target=self._e, daemon=True).start()
        self.res = {}; self.n = 0; self.cv = threading.Condition()
        threading.Thread(target=self._r, daemon=True).start()
        self.ready.wait(180); self.boot = time.time() - t
    def _e(self):
        for l in self.p.stderr:
            s = l.decode(errors="ignore").rstrip(); self.err.append(s)
            if "ready to begin handling requests" in s: self.ready.set()
    def _r(self):
        for l in self.p.stdout:
            d = json.loads(l)
            if d.get("isDuringSearch"): continue
            with self.cv: self.res[d["id"]] = (time.time(), d); self.cv.notify_all()
    def send(self, moves, visits, own=False, hp=False, size=9, pr=0, wrn=0.04, extra=None):
        self.n += 1; i = f"q{self.n}"
        ov = {"reportAnalysisWinratesAs": "BLACK", "wideRootNoise": wrn, "maxTime": 8.0, "ignorePreRootHistory": False}
        if hp: ov["humanSLProfile"] = "rank_9d"
        ov.update(extra or {})
        q = dict(id=i, rules="chinese", priority=pr, analyzeTurns=[len(moves)], maxVisits=visits, komi=7.0 if size == 9 else 6.5, boardXSize=size, boardYSize=size,
                 includeOwnership=own, includeMovesOwnership=own, includePolicy=True, initialStones=[], initialPlayer="B", moves=moves, overrideSettings=ov)
        self.p.stdin.write((json.dumps(q) + "\n").encode()); self.p.stdin.flush(); return i
    def wait(self, ids):
        with self.cv:
            while not all(i in self.res for i in ids): self.cv.wait(1)
        return [self.res[i][1] for i in ids]
    def clear(self):
        self.p.stdin.write(b'{"id":"cc","action":"clear_cache"}\n'); self.p.stdin.flush(); time.sleep(0.4); self.res.pop("cc", None)
    def close(self):
        self.p.stdin.close(); self.p.wait(30)
PROBE = "E5 F6 F4 D6 D4 F5 D5 E4 E6 G5 C5 E3 E7 G6 G4 C6".split()
def turn(e, moves, pl, cands, hpv=8):
    e.clear(); t0 = time.time(); e.wait([e.send(moves, 2500, own=True)]); t1 = time.time()
    ids = []
    for g in cands:
        m = moves + [[pl, g]]; ids.append(e.send(m, 500, pr=100)); ids.append(e.send(m, hpv, hp=True, pr=100))
    e.wait(ids); t2 = time.time()
    e.wait([e.send(moves + [[pl, cands[-1]]], 1000, pr=100)]); t3 = time.time()
    return t1 - t0, t2 - t1, t3 - t2
MID = [["B","G5"],["W","D5"],["B","D7"],["W","F6"],["B","C5"],["W","D6"],["B","C6"],["W","C7"]]
MIDC = "B7 E7 D4 C4 G6 D8 C8 E4 E3 G4 F3".split()
if __name__ == "__main__":
    for name, extra in (("19", ""), ("9", "maxBoardXSizeForNNBuffer=9,maxBoardYSizeForNNBuffer=9"), ("13", "maxBoardXSizeForNNBuffer=13,maxBoardYSizeForNNBuffer=13")):
        e = Eng(extra); print(f"buffer={name} boot={e.boot:.1f}s")
        turn(e, [], "B", PROBE)  # 温まり
        for lab, args in (("first", ([], "B", PROBE, 8)), ("first hp1", ([], "B", PROBE, 1)), ("mid", (MID, "B", MIDC, 8)), ("mid hp1", (MID, "B", MIDC, 1))):
            r = [turn(e, *args) for _ in range(4)]
            print("  %-10s root %.2f  probes %.2f  confirm %.2f  total %.2f" % ((lab,) + tuple(st.median(x[i] for x in r) for i in range(3)) + (st.median(sum(x) for x in r),)), flush=True)
        e.close()
