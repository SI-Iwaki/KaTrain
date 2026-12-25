"""19路の隅 9x9 の局面と着手を、対称・色をそろえた 64bit の値にする。棋譜からの表作りと、表の照合の両方で使う。

隅 = 着手点から見た端までの距離が両方向とも 8 以内（中央の線は対象外）。隅の外の石は見ない。
局面の値は「手番の側の石 / 相手の石」で作る＝黒白を入れ替えても同じ。対角線の折り返しも同一視する。
"""
import random

N = 19
_r = random.Random(20261225)
Z = [[[_r.getrandbits(63) for _ in range(81)] for _ in range(2)] for _ in range(1)][0]  # [0=手番側,1=相手][隅の点]
NB = [[(x + dx) + 19 * (y + dy) for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)) if 0 <= x + dx < N and 0 <= y + dy < N] for y in range(N) for x in range(N)]


def _corner(p):
    x, y = p % N, p // N
    if x == 9 or y == 9:
        return None
    return (x > 9) + 2 * (y > 9), min(x, 18 - x), min(y, 18 - y)


CORNER = [_corner(p) for p in range(361)]


class Board:
    """石を置いて、隅ごとのハッシュを差分で保つ。色は 0=黒 1=白"""

    def __init__(self):
        self.b = [-1] * 361
        self.h = [[[0, 0], [0, 0]] for _ in range(4)]  # [隅][見る側の色][折り返し]
        self.n = [0] * 4

    def _flip(self, p, c, d):
        k = CORNER[p]
        if k is None:
            return
        q, x, y = k
        a, t = y * 9 + x, x * 9 + y
        for me in (0, 1):
            z = Z[0 if me == c else 1]
            self.h[q][me][0] ^= z[a]
            self.h[q][me][1] ^= z[t]
        self.n[q] += d

    def look(self, p, c):
        """打つ前の (局面の値, 着手の番号 0-80, 隅の石数, 隅)。隅の外なら None"""
        k = CORNER[p]
        if k is None:
            return None
        q, x, y = k
        h0, h1 = self.h[q][c]
        a, t = y * 9 + x, x * 9 + y
        if h0 == h1:
            return h0, min(a, t), self.n[q], q
        return (h0, a, self.n[q], q) if h0 < h1 else (h1, t, self.n[q], q)

    def _dead(self, p):
        c, st, seen = self.b[p], [p], {p}
        while st:
            for q in NB[st.pop()]:
                v = self.b[q]
                if v < 0:
                    return None
                if v == c and q not in seen:
                    seen.add(q)
                    st.append(q)
        return seen

    def play(self, p, c):
        if self.b[p] >= 0:
            return False
        self.b[p] = c
        self._flip(p, c, 1)
        for q in NB[p]:
            if self.b[q] == 1 - c:
                d = self._dead(q)
                if d:
                    for s in d:
                        self.b[s] = -1
                        self._flip(s, 1 - c, -1)
        return True
