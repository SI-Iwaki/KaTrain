import sys, os, json, re, subprocess, statistics as st
sys.path.insert(0, os.path.dirname(__file__))
from nnbuf_bench import Eng
log = os.path.expanduser("~/.katrain/logs/game_20261223_040603.log")
pos = {}
for l in open(log, encoding="utf-8", errors="replace"):
    m = re.match(r"Sending query QUERY:\d+: (\{.*\})", l)
    if m: d = json.loads(m.group(1)); pos[json.dumps(d["moves"])] = d["moves"]
pos = list(pos.values())[::2][:300]
vram = lambda: int(subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"], capture_output=True, text=True).stdout)
B9 = "maxBoardXSizeForNNBuffer=9,maxBoardYSizeForNNBuffer=9"
v0 = vram()
e19 = Eng("nnRandomize=false"); e19.wait([e19.send(m, 500) for m in pos[:24]]); v1 = vram()
e9 = Eng("nnRandomize=false," + B9); e9.wait([e9.send(m, 500) for m in pos[:24]]); v2 = vram()
print(f"VRAM base {v0} / +19-buffer {v1 - v0} / +9-buffer {v2 - v1} MiB, both {v2}")
raw = lambda e: [x["rootInfo"] for x in e.wait([e.send(m, 1) for m in pos])]
a, b = raw(e19), raw(e9)
def rep(tag, x, y):
    for k in ("rawLead", "rawWinrate"):
        d = [q[k] - p[k] for p, q in zip(x, y)]
        print(f"{tag} {k}: mean signed {st.mean(d):+.4f}  mean abs {st.mean(map(abs, d)):.4f}  p99 {sorted(map(abs, d))[int(len(d)*.99)]:.4f}")
rep("19 vs 9 same symmetry", a, b)
e19.close(); e9.close()
e = Eng(""); x = raw(e); e.clear(); y = raw(e); e.close()
rep("19 vs 19 random symmetry", x, y)
