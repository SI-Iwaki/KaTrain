"""確認用の一覧の答え合わせ。usage: grade19.py <結果の文字列>（1=速い 2=普通 3=長考 -=未回答・空白は無視）
合格: 赤と緑の取り違え（赤なのに「速い」・緑なのに「長考」）が 20% 以下"""
import json, sys
from color19 import D
K = json.loads((D / "blind19_key.json").read_text(encoding="utf-8")); A = "".join(sys.argv[1:]).replace(" ", ""); assert len(A) == len(K), (len(A), len(K))
P = [(k, a) for k, a in zip(K, A) if a in "123"]; bad = [k["n"] for k, a in P if (k["label"], a) in (("red", "1"), ("green", "3"))]; n = sum(k["label"] in ("red", "green") for k, _ in P)
for l in ("red", "green", "trap", "many", "oldred"): s = [a for k, a in P if k["label"] == l]; print(f"{l:7s} n={len(s):2d} fast {s.count('1')} normal {s.count('2')} long {s.count('3')}")
print(f"mix-up {len(bad)}/{n} = {len(bad)/max(1,n):.0%}", "PASS" if n and len(bad) / n <= 0.2 else "FAIL", bad)
