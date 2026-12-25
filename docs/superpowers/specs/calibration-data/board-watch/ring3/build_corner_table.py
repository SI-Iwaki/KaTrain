"""野狐の棋譜（go-dataset の 9d / Pro）から隅の出現回数の表を作る。対局者名は読まない。1〜2 分。
usage: python build_corner_table.py <foxkifu dir> <out.npz> <min-year>"""
import re, subprocess, sys, time
from multiprocessing import Pool
import numpy as np
from corner import Board

MAXPLY = 120
MV, CM = re.compile(r";\s*([BW])\[([a-s]{2})?\]"), re.compile(r"C\[(?:\\.|[^\]\\])*\]", re.S)


def stream(a):
    p = subprocess.Popen([r"C:\Windows\System32\tar.exe", "-xOf", a], stdout=subprocess.PIPE)
    buf = b""
    while True:
        b = p.stdout.read(1 << 22)
        parts = (buf + b).split(b"(;GM[1]")
        for x in parts[1:-1] if b else parts[1:]:
            yield x
        if not b:
            return
        buf = b"(;GM[1]" + parts[-1] if len(parts) > 1 else buf + b


def main_line(raw):
    """本譜の (色, 点) の列と年。置き碁・途中局面・19路以外は None"""
    t = CM.sub("", raw.decode("utf-8", "replace"))
    head = t[: t.find(";", 1)] if ";" in t[1:] else t
    if "SZ[19]" not in head or "AB[" in head or "AW[" in head or not re.search(r"HA\[0?\]", head):
        return None
    y = re.search(r"DT\[(\d{4})", head)
    end = t.find(")")
    return int(y[1]) if y else 0, [("BW".index(c), (ord(s[1]) - 97) * 19 + ord(s[0]) - 97) if s else None for c, s in MV.findall(t[:end])][:MAXPLY]


def work(job):
    base, chunk, ymin = job
    S, M, G, K = [], [], [], []
    for i, raw in enumerate(chunk):
        r = main_line(raw)
        if r is None or r[0] < ymin or len(r[1]) < 40:
            continue
        b = Board()
        for k, m in enumerate(r[1]):
            if m is None:
                continue
            v = b.look(m[1], m[0])
            if v and v[2] >= 1:
                S.append(v[0]); M.append(v[1]); G.append(base + i); K.append(min(255, v[2]))
            if not b.play(m[1], m[0]):
                break
    return np.array(S, np.uint64), np.array(M, np.uint8), np.array(G, np.uint32), np.array(K, np.uint8)


def jobs(files, ymin):
    base = 0
    for f in files:
        c = []
        for x in stream(f):
            c.append(x)
            if len(c) == 1500:
                yield base, c, ymin
                base += len(c); c = []
        yield base, c, ymin
        base += len(c)


if __name__ == "__main__":
    d, out, ymin = sys.argv[1], sys.argv[2], int(sys.argv[3])
    t0 = time.time()
    with Pool(10) as p:
        R = list(p.imap_unordered(work, jobs([d + "/dl_9d/9d.7z", d + "/dl_pro/Pro.7z", d + "/dl_pro2/Pro2.7z"], ymin)))
    S, M, G, K = (np.concatenate([r[i] for r in R]) for i in range(4))
    print("games", len(np.unique(G)), "corner moves", len(S), f"{time.time()-t0:.0f}s")
    # 同じ対局で同じ (局面, 手) が 2 回出ても 1 回と数える
    o = np.lexsort((G, M, S)); S, M, G, K = S[o], M[o], G[o], K[o]
    keep = np.ones(len(S), bool); keep[1:] = (S[1:] != S[:-1]) | (M[1:] != M[:-1]) | (G[1:] != G[:-1])
    S, M, K = S[keep], M[keep], K[keep]
    new = np.ones(len(S), bool); new[1:] = (S[1:] != S[:-1]) | (M[1:] != M[:-1])
    ix = np.flatnonzero(new); n = np.diff(np.append(ix, len(S)))
    s, m, k = S[ix], M[ix], K[ix]
    us, inv = np.unique(s, return_inverse=True); tot = np.bincount(inv, weights=n).astype(np.int64)
    f = tot[inv] >= 5
    np.savez_compressed(out, s=s[f], m=m[f], k=k[f], n=n[f].astype(np.int32), tot=tot[inv][f].astype(np.int32))
    print("states", len(us), "kept rows", int(f.sum()), "states>=20", int((tot >= 20).sum()), f"{time.time()-t0:.0f}s")
