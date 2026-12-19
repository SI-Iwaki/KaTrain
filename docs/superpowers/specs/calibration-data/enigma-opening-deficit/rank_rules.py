"""natural_frontier_ranks_19.py の出力から、「どの段位まで自然とみなすか」の規則ごとに損の在庫とリードの見込みを比べる（KataGo 不要）。

見込みは粗い: 相手の手ごとの贈り物は実際の対局のまま、AI の手だけを規則の手（無ければ損 0.3 目の手）に置き換えて足し引きする。
"""
import json, statistics as st, sys

d = json.load(open(sys.argv[1], encoding="utf-8"))
P = ("hp", "rank_5d", "rank_3d", "rank_1d", "rank_1k")


def gifts(g):
    T = g["turns"]
    out = []
    for a, b in zip(T, T[1:]):
        pl = next((r for r in a["rows"] if r["m"] == a["played"]), None)
        best = next((r for r in a["rows"] if r["m"] == a["best"]), None)
        own = max(0.0, pl["loss"]) if pl else 0.0
        out.append(b["lead"] - (a["lead"] - own))
    return out + [0.0]


def ok_hp(r, rule, best):
    """9段 hp（と、あれば段位の hp）の条件。hard は本体の「受けが難しい手」の例外（5% 以上）。"""
    h = r["hp"]
    if r["loss"] > rule.get("big", 99) and h < rule.get("bighp", 0):
        return False
    if best["hp"] >= .5 and h < .15:  # 歯止めは 9段の hp で見る
        return False
    hard = h >= .05 and r["find"] <= .5 and r["e"] >= max(.5, .3 * r["loss"], best["e"])
    rank = rule.get("rk") and max(r[p] for p in P[1:4]) >= rule["rk"] and h >= rule["f9"]
    return h >= rule["hp"] or hard or bool(rank)


def choose(t, L, rule):
    b = next((r for r in t["rows"] if r["m"] == t["best"]), None)
    if not (4 <= t["depth"] < 110 and b and b["hp"] < rule.get("forced", .7) and b["e"] < rule.get("trap", 1.0)):
        return None
    top = sorted((r for r in t["rows"] if r["m"] != t["best"] and (r["hp"] >= .05 or rule.get("rk"))), key=lambda r: -r["hp"])[:10]
    ok = [r for r in top if .3 <= r["loss"] <= rule["cap"] and L - r["loss"] >= -25 and ok_hp(r, rule, b)]
    return max(ok, key=lambda r: r["loss"] + .5 * r["e"], default=None)


def run(rule, quiet=False):
    res = []
    for g in d:
        L, lo, at, fires, loss, big = g["turns"][0]["lead"], 99, {}, 0, 0.0, 0
        for t, gift in zip(g["turns"], gifts(g)):
            pick = choose(t, L, rule)
            x = pick["loss"] if pick else .3
            if pick:
                fires += 1; loss += x; big += x >= 3
            L -= x
            lo = min(lo, L)
            L += gift
            at[t["depth"]] = L
        res.append(dict(min=lo, at50=[v for k, v in sorted(at.items()) if k <= 50][-1], at100=[v for k, v in sorted(at.items()) if k <= 100][-1], fires=fires, loss=loss, big=big))
    n = len(res)
    f = lambda k: sum(r[k] for r in res) / n
    print(f"{rule['name']:34s} fires {f('fires'):4.1f} loss {f('loss'):5.1f} >=3: {f('big'):4.1f} | min " + " ".join(f"{r['min']:+4.0f}" for r in res) + f" | <=-5 {sum(r['min']<=-5 for r in res)} <=-10 {sum(r['min']<=-10 for r in res)} of {n} | @50 {f('at50'):+5.1f} @100 {f('at100'):+5.1f}")
    return res


print("games:", " ".join(f"{g['game'][5:]}({g['ai']})" for g in d))
print("actual min lead:", " ".join(f"{min(t['lead'] for t in g['turns'] if t['depth']<110):+.0f}" for g in d), "| @50", " ".join(f"{[t['lead'] for t in g['turns'] if t['depth']<=50][-1]:+.0f}" for g in d))
print("opponent gifts until 50:", " ".join(f"{sum(x for t,x in zip(g['turns'],gifts(g)) if t['depth']<50):.0f}" for g in d), " until 110:", " ".join(f"{sum(gifts(g)):.0f}" for g in d))
now = dict(name="now", hp=.10, cap=6)
# 検算: 今の規則で打った実戦（最後の局）を再現できるか
g = d[-1]
print("\nself-check", g["game"])
for t in g["turns"]:
    c = choose(t, t["lead"], now)
    if c or t["depth"] in ():
        print(f"  {t['depth']:3d} rule {c['m']:4s} loss {c['loss']:.1f} | played {t['played']}", "OK" if c["m"] == t["played"] else "")
print()
run(now)
A = dict(hp=.05, cap=6)
B = dict(hp=.05, cap=15, big=6, bighp=.10)
for rule in (
    dict(A, name="9d5"), dict(hp=.10, cap=15, name="cap15"), dict(B, name="9d5 cap15(big:10%)"), dict(B, bighp=.05, name="9d5 cap15"),
    dict(now, forced=.9, name="forced90"), dict(now, trap=2, name="trap2"), dict(now, trap=99, name="trapALL"),
    dict(now, rk=.10, f9=.02, name="rank1-5d"), dict(B, rk=.10, f9=.02, name="9d5 cap15(big) rank"),
    dict(B, trap=1.5, name="9d5 cap15(big) trap1.5"), dict(B, trap=2, name="9d5 cap15(big) trap2"), dict(B, trap=3, name="9d5 cap15(big) trap3"),
    dict(B, trap=2, forced=.9, name="9d5 cap15(big) trap2 forced90"),
):
    run(rule)
