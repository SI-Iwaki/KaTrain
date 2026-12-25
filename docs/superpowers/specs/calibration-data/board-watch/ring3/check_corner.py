"""corner.py の検算: 差分ハッシュと取り石を、毎回数え直す素朴な実装と比べる。表の上位も出す。usage: check_corner.py <foxkifu dir> <npz>"""
import itertools, sys
import numpy as np
from corner import Board, CORNER, NB, Z
from build_corner_table import stream, main_line


def slow_hash(b, q, me):
    h = [0, 0]
    for p, v in enumerate(b):
        k = CORNER[p]
        if v >= 0 and k and k[0] == q:
            z = Z[0 if me == v else 1]; h[0] ^= z[k[2] * 9 + k[1]]; h[1] ^= z[k[1] * 9 + k[2]]
    return h


def slow_play(b, p, c):
    b[p] = c
    for col in (1 - c, c):
        dead = set()
        for s in range(361):
            if b[s] != col or s in dead: continue
            g, st, free = {s}, [s], False
            while st:
                for r in NB[st.pop()]:
                    if b[r] < 0: free = True
                    elif b[r] == col and r not in g: g.add(r); st.append(r)
            if not free: dead |= g
        for s in dead: b[s] = -1
        if dead: return len(dead)
    return 0


d, npz = sys.argv[1], sys.argv[2]
n = cap = 0
for raw in itertools.islice(stream(d + "/dl_pro/Pro.7z"), 60, 100):
    r = main_line(raw)
    if not r: continue
    B, b = Board(), [-1] * 361
    for m in r[1]:
        if m is None: continue
        assert B.play(m[1], m[0]); cap += slow_play(b, m[1], m[0]); assert b == B.b
        for q in range(4):
            assert B.n[q] == sum(1 for p in range(361) if b[p] >= 0 and CORNER[p] and CORNER[p][0] == q)
            for me in (0, 1): assert slow_hash(b, q, me) == B.h[q][me]
        n += 1
print("moves checked", n, "captured", cap, "OK")
t = np.load(npz); s, m, k, c, tot = (t[x] for x in ("s", "m", "k", "n", "tot"))
o = np.argsort(-c)[:12]
for i in o: print("stones", k[i], "move", divmod(int(m[i]), 9)[::-1], "count", c[i], "of", tot[i])
B = Board(); B.play(3 * 19 + 3, 0)  # 4-4 の石に対する相手の手
v = B.look(2 * 19 + 2, 1); r = np.flatnonzero(s == np.uint64(v[0]))
print("vs lone 4-4 (x,y 0-based -> share)", [(divmod(int(m[i]), 9)[::-1], round(c[i] / tot[i], 3)) for i in r[np.argsort(-c[r])][:6]], "n", tot[r[0]])
