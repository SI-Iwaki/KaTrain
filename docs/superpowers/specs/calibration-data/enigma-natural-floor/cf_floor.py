"""ログの Score 行だけで「自手 hp の床」を後段フィルタとして掛けた反実仮想（KataGo 不要）。"""
import json, sys, re, statistics as st

rows = json.load(open(sys.argv[1], encoding="utf-8"))
floors = [float(x) for x in sys.argv[2].split(",")]
ratio = float(sys.argv[3]) if len(sys.argv) > 3 else 0.0

def choose(scored, best, slack, stddev, min_de=0.2, cheap=0.3):
    b = scored.get(best)
    if b is None:
        return None
    ch = {g: s for g, s in scored.items() if g != best}
    ch = {g: s for g, s in ch.items() if s["E"] - b["E"] >= min_de - 1e-9 or s["vloss"] <= cheap + 1e-9}
    if not ch:
        return None
    top = max(ch.items(), key=lambda kv: (kv[1]["net"], -kv[1]["vloss"]))
    if slack > 0 and stddev > 0:
        band = {g: s for g, s in ch.items() if s["net"] >= top[1]["net"] - slack}
        pick = max(band.items(), key=lambda kv: (kv[1]["prox"], kv[1]["net"], -kv[1]["vloss"]))
    else:
        pick = top
    return pick[0] if pick[1]["net"] >= b["net"] - 1e-9 else None

slack = float(sys.argv[4]) if len(sys.argv) > 4 else None
for floor in floors:
    agree = total = changed = to_best = to_other = 0
    d_vloss = []; d_e = []; d_hp = []; match_swap = 0; swapped_fixed = 0; swapped_total = 0
    for r in rows:
        if r["kind"] not in ("deviate", "best") or r.get("best") not in r["scores"]:
            continue
        sc = r["scores"]
        # 局所性の設定は Locality 行が無いので既定: ファイルごとに分からない → Band 行の有無で推定せず prox の付いた全件で slack 0.3/0.5 を試す
        stddev = 1.0 if any(s["prox"] < 0.999 for s in sc.values()) else 0.0
        sl = slack if slack is not None else 0.3
        base = choose(sc, r["best"], sl, stddev)
        logged = None if r["kind"] == "best" else r["move"]
        total += 1
        if base == logged:
            agree += 1
        top_hp = max(s["own_hp"] for s in sc.values())
        thr = max(floor, ratio * top_hp)
        f_sc = {g: s for g, s in sc.items() if g == r["best"] or s["own_hp"] >= thr}
        new = choose(f_sc, r["best"], sl, stddev)
        if new != logged:
            changed += 1
            old_s = sc[logged] if logged else sc[r["best"]]
            new_s = sc[new] if new else sc[r["best"]]
            d_vloss.append(new_s["vloss"] - old_s["vloss"]); d_e.append(new_s["E"] - old_s["E"])
            if new is None:
                to_best += 1
            else:
                to_other += 1
            if "swap" in r:
                swapped_fixed += 1
                if (new or r["best"]) == r["swap"]:
                    match_swap += 1
        if "swap" in r and r["kind"] == "deviate":
            swapped_total += 1
    n_dev_before = sum(1 for r in rows if r["kind"] == "deviate")
    print(f"floor={floor:.3f} ratio={ratio} agree(floor0 replay)={agree}/{total} changed={changed} (->best {to_best}, ->other dev {to_other}) "
          f"dvloss={st.mean(d_vloss) if d_vloss else 0:+.2f} dE={st.mean(d_e) if d_e else 0:+.2f} "
          f"swapped-dev fixed {swapped_fixed}/{swapped_total} (= user's move {match_swap})")
