"""難解＋第2世代 Task 2（擬装自然度ボーナス・reply_rare 減衰）のオフライン検算（KataGo 不要）。

入力: calibration-data/enigma-natural-floor/{e19,e13}.json（parse_enigma.py が実戦ログの Score 行から作ったもの。
2026-11〜12 の対局＝レポート引き下げ・自然さの床より前）。

手順:
  1. 記録された net を旧式（E + reply_rare + w_own*prox*gate*own_rare − cw*loss）で再構成し、手番ごとに
     w_own（ヨセは 0）と cw を逆算する。再構成が合わない手番は除外して数を出す。
  2. 3 つの腕で通常の外し（ΔE 床 → 局所性の帯 → net 比較）を選び直す:
       logged : 記録の net のまま（床なし・ΔE 床の絶対罠免除なし）＝リプレイ一致の確認
       task1  : レポート引き下げ ON の現行（最善手の own_rare 0・ΔE 床の絶対罠免除 E>=2.0/find<=0.25・自然さの床）
       task2  : task1 ＋挑戦者の own_rare を擬装自然度へ・reply_rare を E で減衰（ai.enigma9_deceptive_natural_score）
  3. 外し率・外した手の own_hp 帯・E/find/vloss・罠を壊す外し（best_E>=0.5 で E<0.7*best_E）・ΔE 床の安い経路で
     通った外し・0.4 目の小技（E<0.60・find<=0.25）・罠の輪（旧判定／レポート判定）・ユーザーが盤面監視で
     差し替えた外しの解消を数える。

限界: 通常の外しの選び直しだけを見る。外しが減った手番で出口（Report fallback）や勝勢の差し替えが何を打つかは
このデータでは分からない（lead_after・勝率・9段候補の注入が無い）＝一致率への正味の効果は同じ局面の再計測で測る。
自然さの床は「読む前に落とす」ので、実戦では落ちた手の代わりに別の手が読まれる（ここでは単に除くだけ）。

使い方: python v2_task2_offline_check.py [--slack19 0.4 --slack13 0.3 --floor19 0.01 --floor13 0.001]
"""

import argparse
import json
import os
import statistics as st
import sys

os.environ.setdefault("KIVY_NO_ARGS", "1")
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", "..", "..", ".."))
sys.path.insert(0, ROOT)
from katrain.core import ai as ai_mod  # noqa: E402

NF = os.path.join(HERE, "..", "enigma-natural-floor")
BOOK = ai_mod.ENIGMA9_HP_BOOK
FADE = ai_mod.ENIGMA9_OWN_RARE_FIND_FADE
EPS = 1e-9

W_NAT = 0.45  # spec 改修1 の値（ai.enigma9_deceptive_natural_score と一致することを assert で確かめる）
NAT_HP_REF = 0.20
REPLY_E_REF = 1.0
FIND_GATE_START = 0.50


def rarity(hp):
    return max(0.0, 1.0 - max(0.0, hp) / BOOK)


def gate(find):
    return ai_mod.enigma9_own_rare_find_gate(find)


def spec_task2_net(loss, e, find, own_hp, w_nat, cw, prox):
    """spec 改修1 の式をそのまま書いたもの（ai.py の実装と突き合わせる）。"""
    eff_reply = 1.0 * rarity(find) * min(1.0, max(0.25, e / REPLY_E_REF))
    if find <= FIND_GATE_START:
        nat_gate = 1.0
    else:
        nat_gate = max(0.0, (FADE - find) / (FADE - FIND_GATE_START))
    nat = w_nat * prox * nat_gate * min(1.0, max(0.0, own_hp) / NAT_HP_REF)
    return e + eff_reply + nat - cw * max(0.0, loss)


def old_bonus(s, w_own, logged=False):
    prox = s.get("prox_log", s["prox"]) if logged else s["prox"]
    return rarity(s["find"]) + w_own * prox * gate(s["find"]) * rarity(s["own_hp"])


def reconstruct(row):
    """w_own と cw を逆算する。返り値 (w_own, cw, max_abs_err)。"""
    sc = row["scores"]
    best_fit = None
    for w_own in (1.0, 0.0):
        res = {g: s["net"] - s["E"] - old_bonus(s, w_own, logged=True) for g, s in sc.items()}
        free = [abs(res[g]) for g, s in sc.items() if s["vloss"] <= 0]
        paid = [(-res[g] / s["vloss"]) for g, s in sc.items() if s["vloss"] > 0.05]
        cw = st.median(paid) if paid else 1.0
        err = max([abs(res[g] + cw * max(0.0, s["vloss"])) for g, s in sc.items()] + free + [0.0])
        if best_fit is None or err < best_fit[2]:
            best_fit = (w_own, cw, err)
    return best_fit


def choose(sc, best, slack, stddev, min_de, cheap, abs_e, floor):
    b = sc.get(best)
    if b is None:
        return None, None
    ch = {}
    route = {}
    for g, s in sc.items():
        if g == best:
            continue
        if s["own_hp"] < floor - EPS:
            continue
        de_ok = s["E"] - b["E"] >= min_de - EPS
        cheap_ok = s["vloss"] <= cheap + EPS
        abs_ok = abs_e > 0 and s["E"] >= abs_e - EPS and s["find"] <= ai_mod.ENIGMA_REPORT_ABS_TRAP_MAX_FIND + EPS
        if de_ok or cheap_ok or abs_ok:
            ch[g] = s
            route[g] = "dE" if de_ok else ("abs" if abs_ok else "cheap")
    if not ch:
        return None, None
    top = max(ch.items(), key=lambda kv: (kv[1]["net"], -kv[1]["vloss"]))
    if slack > 0 and stddev > 0:
        band = {g: s for g, s in ch.items() if s["net"] >= top[1]["net"] - slack - EPS}
        pick = max(band.items(), key=lambda kv: (kv[1]["prox"], kv[1]["net"], -kv[1]["vloss"]))
    else:
        pick = top
    if pick[1]["net"] >= b["net"] - EPS:
        return pick[0], route[pick[0]]
    return None, None


def arm_scores(row, arm, w_own, cw):
    sc = row["scores"]
    best = row["best"]
    out = {}
    for g, s in sc.items():
        loss = s["vloss"]
        if arm == "logged":
            net = s["net"]
        elif arm == "task1":
            ow = 0.0 if g == best else w_own
            net = s["E"] + old_bonus(s, ow) - cw * max(0.0, loss)
        elif arm == "task2":
            in_yose = w_own == 0.0
            w_nat = 0.0 if (g == best or in_yose) else W_NAT
            net = spec_task2_net(loss, s["E"], s["find"], s["own_hp"], w_nat, cw, s["prox"])
            net_ai = ai_mod.enigma9_deceptive_natural_score(
                loss, s["E"], s["find"], s["own_hp"], w_nat=w_nat, cost_weight=cw, locality=s["prox"]
            )
            assert abs(net_ai - net) < 1e-9, (g, net_ai, net)
        else:
            raise ValueError(arm)
        out[g] = {**s, "net": net}
    return out


def summarize(label, picks, rows_by_id):
    n = len(picks)
    dev = [(rid, g, r) for rid, (g, r) in picks.items() if g is not None]
    d = len(dev)
    hp = [rows_by_id[rid]["scores"][g]["own_hp"] for rid, g, _ in dev]
    e = [rows_by_id[rid]["scores"][g]["E"] for rid, g, _ in dev]
    f = [rows_by_id[rid]["scores"][g]["find"] for rid, g, _ in dev]
    vl = [max(0.0, rows_by_id[rid]["scores"][g]["vloss"]) for rid, g, _ in dev]
    all_vl = [
        max(0.0, rows_by_id[rid]["scores"][g]["vloss"]) if g is not None else 0.0 for rid, (g, _) in picks.items()
    ]
    all_e = [
        rows_by_id[rid]["scores"][g if g is not None else rows_by_id[rid]["best"]]["E"] for rid, (g, _) in picks.items()
    ]
    lower_e = 0
    breaks = 0
    tiny = 0
    ring_old = ring_new = 0
    routes = {}
    for rid, g, rt in dev:
        r = rows_by_id[rid]
        s = r["scores"][g]
        be = r["scores"][r["best"]]["E"]
        lower_e += s["E"] < be - EPS
        breaks += be >= 0.5 and s["E"] < 0.7 * be - EPS
        tiny += s["E"] < 0.60 and s["find"] <= 0.25
        ring_old += s["E"] - be >= ai_mod.TRAP_MIN_DELTA_E
        ring_new += ai_mod.enigma_report_ring_trap(s["E"] - be, s["E"], s["find"])
        routes[rt] = routes.get(rt, 0) + 1

    def pct(k):
        return 100.0 * k / d if d else 0.0

    b5 = sum(h < 0.05 for h in hp)
    b2 = sum(h < 0.02 for h in hp)
    b05 = sum(h < 0.005 for h in hp)
    b25 = sum(h >= 0.25 for h in hp)
    print(
        f"  {label:7s} dev {d}/{n} ({100.0 * d / n:.1f}%)  hp<5% {b5} ({pct(b5):.1f}%)  <2% {b2} ({pct(b2):.1f}%)  "
        f"<0.5% {b05} ({pct(b05):.1f}%)  >=25% {b25} ({pct(b25):.1f}%)  mean hp {st.mean(hp) if hp else 0:.3f}"
    )
    print(
        f"          dev: E {st.mean(e) if e else 0:.2f} find {st.mean(f) if f else 0:.3f} vloss {st.mean(vl) if vl else 0:.2f}"
        f"  | all turns: E {st.mean(all_e):.2f} vloss {st.mean(all_vl):.2f}"
        f"  | E<best {lower_e}  break(best>=0.5,E<0.7b) {breaks}  routes {routes}"
    )
    print(
        f"          small tricks (E<0.60, find<=0.25) {tiny}  ring trap: old rule {ring_old} / report rule {ring_new}"
    )


def infer_sigma(rows):
    """ファイルごとに記録時の局所性 σ を推定する（prox = exp(-d^2 / 2σ^2) の d^2 が整数に最も近い σ）。"""
    import collections
    import math

    byfile = collections.defaultdict(list)
    for r in rows:
        for s in r["scores"].values():
            if 0.02 < s["prox"] < 0.98:
                byfile[r["file"]].append(s["prox"])
    out = {}
    for fn, ps in byfile.items():
        cands = [1, 1.5, 2, 2.5, 3, 3.5, 4, 5, 6]
        out[fn] = min(cands, key=lambda sg: sum(abs(x - round(x)) for x in (-2 * sg * sg * math.log(p) for p in ps)))
    return out


def rescale_prox(rows, sigma_now):
    """記録時の σ の prox を、いまのローカル設定の σ の prox に換算する（最寄りのアンカーは σ に依らない）。"""
    sig = infer_sigma(rows)
    for r in rows:
        so = sig.get(r["file"])
        if not so or sigma_now <= 0:
            continue
        k = (so / sigma_now) ** 2
        for s in r["scores"].values():
            s["prox_log"] = s["prox"]
            if s["prox"] < 0.999:
                s["prox"] = s["prox"] ** k if s["prox"] > 0 else 0.0
    return sig


def run(board, slack, floor, sigma_now=0.0):
    rows = json.load(open(os.path.join(NF, f"e{board}.json"), encoding="utf-8"))
    rows = [r for r in rows if r["kind"] in ("deviate", "best") and r.get("best") in r.get("scores", {})]
    if sigma_now > 0:
        import collections

        sig = rescale_prox(rows, sigma_now)
        print(f"== {board}: prox rescaled to sigma {sigma_now} (logged sigma per file {dict(collections.Counter(sig.values()))});"
              " (net reconstructed with the logged prox)")
    rows_by_id = {}
    fits = {}
    bad = 0
    yose = 0
    for i, r in enumerate(rows):
        fit = reconstruct(r)
        if fit[2] > 0.03:
            bad += 1
            continue
        rows_by_id[i] = r
        fits[i] = fit
        yose += fit[0] == 0.0
    print(f"== {board}: rows {len(rows)}  reconstructed {len(rows_by_id)} (bad fit {bad})  w_own=0 (yose) {yose}")
    picks = {}
    for arm in ("logged", "task1", "task2"):
        picks[arm] = {}
        for rid, r in rows_by_id.items():
            w_own, cw, _ = fits[rid]
            sc = arm_scores(r, arm, w_own, cw)
            stddev = 1.0 if any(s["prox"] < 0.999 for s in sc.values()) else 0.0
            if arm == "logged":
                g, rt = choose(sc, r["best"], slack, stddev, 0.2, 0.3, 0.0, 0.0)
            else:
                g, rt = choose(sc, r["best"], slack, stddev, 0.2, 0.3, ai_mod.ENIGMA_REPORT_ABS_TRAP_E, floor)
            picks[arm][rid] = (g, rt)
    agree = sum(
        1 for rid, r in rows_by_id.items() if picks["logged"][rid][0] == (r["move"] if r["kind"] == "deviate" else None)
    )
    print(f"  replay of logged net: {agree}/{len(rows_by_id)} turns match the logged move")
    for arm in ("logged", "task1", "task2"):
        summarize(arm, picks[arm], rows_by_id)
    changed = [rid for rid in rows_by_id if picks["task1"][rid][0] != picks["task2"][rid][0]]
    to_best = sum(1 for rid in changed if picks["task2"][rid][0] is None)
    from_best = sum(1 for rid in changed if picks["task1"][rid][0] is None)
    print(
        f"  task1 -> task2: changed {len(changed)} (dev->best {to_best}, best->dev {from_best}, dev->other dev "
        f"{len(changed) - to_best - from_best})"
    )
    swaps = [rid for rid, r in rows_by_id.items() if r["kind"] == "deviate" and "swap" in r]
    for arm in ("task1", "task2"):
        gone = sum(1 for rid in swaps if picks[arm][rid][0] != rows_by_id[rid]["move"])
        same_as_user = sum(
            1 for rid in swaps if (picks[arm][rid][0] or rows_by_id[rid]["best"]) == rows_by_id[rid]["swap"]
        )
        print(
            f"  user-swapped deviations ({len(swaps)}): {arm} no longer plays the logged move {gone}, "
            f"plays the user's move {same_as_user}"
        )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--slack19", type=float, default=0.4)
    ap.add_argument("--slack13", type=float, default=0.3)
    ap.add_argument("--floor19", type=float, default=0.01)
    ap.add_argument("--floor13", type=float, default=0.001)
    ap.add_argument("--sigma19", type=float, default=5.0)
    ap.add_argument("--sigma13", type=float, default=1.0)
    a = ap.parse_args()
    run("19", a.slack19, a.floor19)
    run("13", a.slack13, a.floor13)
    print()
    print("#### same, with locality prox converted to the current local sigma (19: 5.0, 13: 1.0)")
    run("19", a.slack19, a.floor19, a.sigma19)
    run("13", a.slack13, a.floor13, a.sigma13)


if __name__ == "__main__":
    main()
