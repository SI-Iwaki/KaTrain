"""19路＋の対局ログを着手ごとに分解し、最善手になった理由と床（Drop own hp）の効き方を局ごとに並べる。

注意: 床で落ちた手（Drop … own hp）は vloss つきの行だけを数える。2026-12-20 の高速化より後のログには vloss が出ないので 0 件になる。
"""
import re
import sys
from collections import Counter

sys.path.insert(0, sys.argv[1])
from parse_enigma import parse  # noqa: E402

LOGS = sys.argv[2:]


def reasons(path):
    """手番ごと（Generating move〜Move generation complete）の補助情報: 床で落ちた数・最善手の理由・消費モード。"""
    lines = open(path, encoding="utf-8", errors="replace").read().splitlines()
    out = []
    cur = None
    for l in lines:
        if "Generating move using" in l:
            cur = {"drops": [], "spend": False, "expl": "", "deltae": 0, "scored": 0, "pool": None}
            continue
        if cur is None:
            continue
        m = re.search(r"Drop (\S+): own hp ([\d.]+) < floor [\d.]+ \(vloss (-?[\d.]+)", l)
        if m:
            cur["drops"].append((m.group(1), float(m.group(2)), float(m.group(3))))
        if "Strategy] Spend:" in l:
            cur["spend"] = True
        if "Strategy] Score " in l:
            cur["scored"] += 1
        m = re.search(r"Strategy\] Pool: (.*)", l)
        if m:
            cur["pool"] = m.group(1)[:80]
        if l.startswith("Move generation complete:"):
            cur["expl"] = l.split(" -- ", 1)[1] if " -- " in l else l
            out.append(cur)
            cur = None
    return out


def best_reason(expl):
    for key, name in [
        ("opening", "序盤の9段委譲"),
        ("HumanStyle", "序盤の9段委譲"),
        ("most confusing", "比較で最善手が勝った"),
        ("no safe", "安全な外し候補なし"),
        ("no admissible", "安全な外し候補なし"),
        ("budget", "予算なし（ヨセ・劣勢）"),
        ("behind", "劣勢"),
        ("terminal", "終局帯"),
        ("pass", "パス"),
    ]:
        if key.lower() in expl.lower():
            return name
    return "その他: " + expl[:60]


for path in LOGS:
    rows = parse(path.replace("\\", "/"))
    extra = reasons(path)
    name = path.split("/")[-1]
    kinds = Counter(r["kind"] for r in rows)
    print(f"=== {name}: AI 手番 {len(rows)}（ログの手番 {len(extra)}） kind={dict(kinds)}")
    # 補助情報は Move generation complete の順で対応づく
    if len(extra) != len(rows):
        print("  (行数の対応がずれている: parse", len(rows), "extra", len(extra), ")")
    br = Counter()
    for r, e in zip(rows, extra):
        if r["kind"] == "best":
            br[best_reason(e["expl"])] += 1
    print("  最善手の理由:", dict(br))
    n_spend = sum(1 for e in extra if e["spend"])
    n_drop_turns = sum(1 for e in extra if e["drops"])
    print(f"  消費モードの手番 {n_spend}・床で落ちた候補がある手番 {n_drop_turns}・落ちた候補の総数 {sum(len(e['drops']) for e in extra)}")
    leads = [r.get("lead") for r in rows if r.get("lead") is not None]
    if leads:
        print(f"  lead（記録のある手番）: 最小 {min(leads):.1f}・中央 {sorted(leads)[len(leads)//2]:.1f}・最大 {max(leads):.1f}")
    for r, e in zip(rows, extra):
        if r["kind"] == "best" and e["drops"]:
            surv = [g for g in r["scores"] if g != r.get("best")]
            low = sorted(e["drops"], key=lambda d: d[2])[:3]
            print(
                f"    d{r['depth']} best {r['move']} | 床で落ちた {len(e['drops'])}（安い順 "
                + ", ".join(f"{g} hp{h*100:.1f}% vl{v:.1f}" for g, h, v in low)
                + f"） 残った挑戦者 {len(surv)} | {best_reason(e['expl'])}"
            )
