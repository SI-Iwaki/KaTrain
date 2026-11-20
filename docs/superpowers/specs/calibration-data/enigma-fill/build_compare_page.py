# -*- coding: utf-8 -*-
"""ownership_trace.py の出力から、実戦を候補の指標で並べて見るページを作る（KataGo 不要）。

    python docs/superpowers/specs/calibration-data/enigma-fill/build_compare_page.py [--dir DIR] [--out FILE]

<dir>/trace_*.json を読み、局ごとの指標を計算して HTML（既定 realgames-compare.html）と表（ASCII）を出す。
「同じ手数の平均との差」は、その手数まで打たれた全局の平均曲線を引いた残差を 20 手目以降で平均したもの＝対局の長さに依らない。
"""
import argparse
import glob
import json
import os
import statistics as st

HERE = os.path.dirname(os.path.abspath(__file__))
START = 20  # 序盤（ほぼ全点が未確定）は除く

METRICS = [
    # key, 名前, 説明, 大きいほど上に並べるか
    (
        "terr_nk_x",
        "地が決まらない（取り跡を除く）",
        "両者の確定した地（空点）から取った石の跡ぶんを引いた点数が、同じ手数の平均より何点少ないか。マイナスが大きいほど、石を取る以外の形では地が固まっていない",
        False,
    ),
    ("terr_x", "地が決まらない", "両者の確定した地（空点）の合計が、同じ手数の平均より何点少ないか。マイナスが大きいほど地が固まるのが遅い", False),
    ("unsettled_x", "未確定の点の多さ", "どちらのものか決まっていない点（石も空点も）が、同じ手数の平均より何点多いか", True),
    ("weak_x", "不安定な石の多さ", "生死が決まっていない石（両者）が、同じ手数の平均より何個多いか", True),
    ("terr20", "地が固まり始める遅さ", "両者の確定した地（取り跡を除く）が初めて 20 点に達した手数。達する前に終わった局は末尾に置く", True),
    ("opp_terr_x", "相手の地の少なさ", "相手の確定した地（空点）が、同じ手数の平均より何点少ないか", False),
    ("opp_damage", "取った石・殺した石", "終局時に取っていた相手の石と、盤上に残る相手の死んだ石の合計", True),
    ("ai_damage", "取られた石・死んだ石", "終局時に取られていた自分の石と、盤上に残る自分の死んだ石の合計", True),
    ("opp_loss", "相手の損失", "相手の 1 手あたりの損失（目）", True),
    ("n_moves", "手数", "対局の手数", True),
]
SIGNED = ("terr_nk_x", "terr_x", "opp_terr_x", "weak_x", "unsettled_x")


def load(dir_):
    games = []
    for p in sorted(glob.glob(os.path.join(dir_, "trace_*.json"))):
        d = json.load(open(p, encoding="utf-8"))
        if len(d["rows"]) >= START + 5:
            for r in d["rows"]:
                r["terr"] = r["ai_terr"] + r["opp_terr"]
                r["terr_nk"] = max(0, r["ai_terr"] - r["caps_by_ai"]) + max(0, r["opp_terr"] - r["caps_by_opp"])
                r["terr_nk8"] = max(0, r.get("ai_terr8", 0) - r["caps_by_ai"]) + max(0, r.get("opp_terr8", 0) - r["caps_by_opp"])
                r["weak"] = r["ai_weak"] + r["opp_weak"]
            games.append(d)
    return games


def mean_curves(games, keys):
    curves = {k: {} for k in keys}
    maxd = max(r["depth"] for g in games for r in g["rows"])
    for t in range(maxd + 1):
        for k in keys:
            vals = [r[k] for g in games for r in g["rows"] if r["depth"] == t]
            if len(vals) >= 3:
                curves[k][t] = st.mean(vals)
    return curves


def compute(games):
    curves = mean_curves(games, ("opp_terr", "ai_terr", "terr", "terr_nk", "terr_nk8", "weak", "unsettled"))

    def resid(g, k):
        v = [r[k] - curves[k][r["depth"]] for r in g["rows"] if r["depth"] >= START and r["depth"] in curves[k]]
        return round(st.mean(v), 1) if v else 0.0

    out = []
    for g in games:
        rows = g["rows"]
        ai = g["ai"]
        opp = "W" if ai == "B" else "B"
        opp_losses = [max(0.0, b["lead"] - a["lead"]) for a, b in zip(rows, rows[1:]) if b["player"] == opp and b["depth"] == a["depth"] + 1]
        last = rows[-1]
        name = g["game"]
        out.append(
            dict(
                game=name,
                label="%s/%s %s:%s" % (name[9:11], name[11:13], name[14:16], name[16:18]),
                ai=ai,
                n_moves=g["n_moves"],
                final_lead=round(last["lead"], 1),
                opp_terr_x=resid(g, "opp_terr"),
                terr_nk_x=resid(g, "terr_nk"),
                terr20=next((r["depth"] for r in rows if r["terr_nk"] >= 20), None),
                terr_nk8_x=resid(g, "terr_nk8"),
                terr_x=resid(g, "terr"),
                weak_x=resid(g, "weak"),
                unsettled_x=resid(g, "unsettled"),
                opp_damage=last["caps_by_ai"] + last["opp_dead"],
                ai_damage=last["caps_by_opp"] + last["ai_dead"],
                opp_loss=round(st.mean(opp_losses), 2) if opp_losses else 0.0,
                end=dict(
                    empties=last["empties"],
                    ai_terr=last["ai_terr"],
                    opp_terr=last["opp_terr"],
                    open=last["open"],
                    caps_by_ai=last["caps_by_ai"],
                    opp_dead=last["opp_dead"],
                    caps_by_opp=last["caps_by_opp"],
                    ai_dead=last["ai_dead"],
                ),
                opp_curve=[[r["depth"], r["terr_nk"]] for r in rows],
                ai_curve=[[r["depth"], r["unsettled"]] for r in rows],
                size=g["size"],
                board=g["final_board"],
                own=g["final_ownership"],
            )
        )
    return out, {t: round(v, 1) for t, v in curves["terr_nk"].items()}


PAGE = r"""<!doctype html>
<html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>実戦の並べ替え</title>
<style>
:root{--bg:#f6f4ee;--card:#fffdf8;--ink:#23211c;--sub:#6b665b;--line:#d9d3c4;--acc:#9a4b1f;--opp:#c2452d;--me:#2c6a8f;--open:#e09a3a}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.6 "Yu Gothic UI","Hiragino Sans","Noto Sans JP",system-ui,sans-serif}
main{max-width:1180px;margin:0 auto;padding:20px 16px 60px}
h1{font-size:20px;margin:0 0 6px}
p.lead{margin:0 0 14px;color:var(--sub);max-width:72ch}
.bar{position:sticky;top:0;background:var(--bg);padding:10px 0;border-bottom:1px solid var(--line);z-index:2}
.row{display:flex;flex-wrap:wrap;gap:6px;align-items:center}
.bar button{font:inherit;padding:6px 10px;border:1px solid var(--line);background:var(--card);border-radius:6px;cursor:pointer;color:var(--ink)}
.bar button[aria-pressed=true]{background:var(--acc);border-color:var(--acc);color:#fff}
button:focus-visible{outline:2px solid var(--acc);outline-offset:2px}
#desc{margin:8px 0 0;color:var(--sub);min-height:1.6em}
.legend{display:flex;flex-wrap:wrap;gap:6px 14px;font-size:12px;color:var(--sub);margin-top:6px}
.sw{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:4px;vertical-align:-1px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(250px,1fr));gap:14px;margin-top:16px}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px}
.head{display:flex;justify-content:space-between;align-items:baseline;gap:8px}
.rank{font-variant-numeric:tabular-nums;color:var(--acc);font-weight:700}
.name{font-weight:700;font-variant-numeric:tabular-nums}
.meta{color:var(--sub);font-size:12px;text-align:right}
.val{font-size:22px;font-weight:700;font-variant-numeric:tabular-nums;margin:2px 0 6px}
.val small{font-size:12px;font-weight:400;color:var(--sub);margin-left:6px}
svg{display:block;width:100%;height:auto}
.cap{font-size:11px;color:var(--sub);margin:6px 0 2px}
.endline{font-size:12px;color:var(--sub);margin-top:6px;font-variant-numeric:tabular-nums}
dl{display:grid;grid-template-columns:1fr auto;gap:0 8px;margin:8px 0 0;font-size:12px}
dt{color:var(--sub)}dd{margin:0;text-align:right;font-variant-numeric:tabular-nums}
.on{color:var(--acc)!important;font-weight:700}
.pick{display:flex;gap:4px;margin-top:10px}
.pick button{flex:1;font:inherit;font-size:12px;padding:5px 0;border:1px solid var(--line);background:#fff;border-radius:6px;cursor:pointer;color:var(--ink)}
.pick button[aria-pressed=true]{background:var(--ink);color:#fff;border-color:var(--ink)}
.out{margin-top:26px;border-top:1px solid var(--line);padding-top:14px}
.out textarea{width:100%;height:120px;font:12px/1.5 Consolas,monospace;border:1px solid var(--line);border-radius:6px;padding:8px;background:#fff;color:var(--ink)}
</style></head><body><main>
<h1>直近の実戦 __N__ 局を、指標ごとに並べ替える</h1>
<p class="lead">難解＋（13路）の 11/15〜11/19 の監視対局です。ボタンで指標を選ぶと、その指標で上位の局から並びます。狙いは「両者とも簡明に地を取る手が打てない状態が続く碁」なので、地が固まるのが遅い局・未確定の点が多い局が上に来るようにしてあります。あなたが「こういう碁にしたい」と感じる局が上に集まる指標を探してください。各局の下のボタンで印を付けると、いちばん下に貼り付け用の文ができます。</p>
<div class="bar"><div class="row" id="btns"></div><div id="desc"></div>
<div class="legend"><span><span class="sw" style="background:var(--me)"></span>自分（AI）の確定した地</span><span><span class="sw" style="background:var(--opp)"></span>相手の確定した地</span><span><span class="sw" style="background:var(--open)"></span>まだ決まっていない空点</span><span>× ＝死んだ石</span><span>橙の縁＝生死が決まっていない石</span></div></div>
<div class="grid" id="grid"></div>
<div class="out"><strong>貼り付け用</strong>（印を付けた局だけ出ます）<textarea id="out" readonly></textarea></div>
</main>
<script>
const METRICS=__METRICS__, SIGNED=__SIGNED__, GAMES=__GAMES__, MEAN=__MEAN__;
let cur=METRICS[0].key; const picks={};
function board(g){
  const n=g.size, c=20, pad=12, w=pad*2+c*(n-1), sg=g.ai=="B"?1:-1;
  let s=`<svg viewBox="0 0 ${w} ${w}" role="img" aria-label="最終局面"><rect width="${w}" height="${w}" rx="4" fill="#e3c078"/>`;
  const st={}; g.board.forEach(b=>st[b[0]+","+b[1]]=b[2]);
  for(let y=0;y<n;y++)for(let x=0;x<n;x++){ if(st[x+","+y])continue; const o=g.own[y*n+x]*sg;
    const f=o>=0.9?"#2c6a8f":o<=-0.9?"#c2452d":"#e09a3a";
    s+=`<rect x="${pad+x*c-5.5}" y="${pad+y*c-5.5}" width="11" height="11" rx="2" fill="${f}" opacity=".8"/>`; }
  for(let i=0;i<n;i++){ const p=pad+i*c; s+=`<path d="M${pad} ${p}H${w-pad}M${p} ${pad}V${w-pad}" stroke="#7a5a22" stroke-width=".8"/>`; }
  g.board.forEach(b=>{ const o=g.own[b[1]*n+b[0]]*(b[2]=="B"?1:-1), cx=pad+b[0]*c, cy=pad+b[1]*c, weak=Math.abs(o)<0.6, dead=o<=-0.6;
    s+=`<circle cx="${cx}" cy="${cy}" r="9" fill="${b[2]=="B"?"#1c1c1c":"#fafafa"}" stroke="${weak?"#e07b12":"#333"}" stroke-width="${weak?2.4:.8}"/>`;
    if(dead) s+=`<path d="M${cx-4.5} ${cy-4.5}L${cx+4.5} ${cy+4.5}M${cx+4.5} ${cy-4.5}L${cx-4.5} ${cy+4.5}" stroke="${b[2]=="B"?"#fff":"#c2452d"}" stroke-width="2"/>`; });
  return s+"</svg>";
}
function line(pts,X,Y){ return pts.map((p,i)=>(i?"L":"M")+X(p[0]).toFixed(1)+" "+Y(p[1]).toFixed(1)).join(""); }
function spark(g){
  const W=240,H=64,maxT=170,maxU=170; const X=t=>t/maxT*W, Y=u=>H-2-Math.min(u,maxU)/maxU*(H-4);
  const m=line(Object.keys(MEAN).map(Number).sort((a,b)=>a-b).map(t=>[t,MEAN[t]]),X,Y);
  return `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="地の推移"><rect width="${W}" height="${H}" fill="#fff" stroke="#d9d3c4"/><path d="${m}" fill="none" stroke="#c2452d" stroke-dasharray="3 3" opacity=".6"/><path d="${line(g.ai_curve,X,Y)}" fill="none" stroke="#2c6a8f" stroke-width="1.6"/><path d="${line(g.opp_curve,X,Y)}" fill="none" stroke="#c2452d" stroke-width="1.8"/></svg>`;
}
function fmt(k,v){ return v===null?"未到達":(SIGNED.includes(k)&&v>0?"+":"")+v; }
function render(){
  const m=METRICS.find(x=>x.key==cur); document.getElementById("desc").textContent=m.name+"： "+m.desc;
  document.querySelectorAll("#btns button").forEach(b=>b.setAttribute("aria-pressed",b.dataset.k==cur));
  const gs=[...GAMES].sort((a,b)=>(a[cur]===null)-(b[cur]===null)||(m.high?b[cur]-a[cur]:a[cur]-b[cur]));
  document.getElementById("grid").innerHTML=gs.map((g,i)=>{const e=g.end; return `<section class="card"><div class="head"><span><span class="rank">${i+1}</span> <span class="name">${g.label}</span></span><span class="meta">AI ${g.ai=="B"?"黒":"白"}・${g.n_moves}手・最終 ${g.final_lead>0?"+":""}${g.final_lead}目</span></div>
  <div class="val">${fmt(cur,g[cur])}<small>${m.name}</small></div>${board(g)}
  <div class="endline">最終局面: 空点 ${e.empties}（自分の地 ${e.ai_terr}・相手の地 ${e.opp_terr}・未定 ${e.open}）／取った石 ${e.caps_by_ai}＋殺した石 ${e.opp_dead}／取られた石 ${e.caps_by_opp}＋死んだ石 ${e.ai_dead}</div>
  <div class="cap">推移（赤＝確定した地〈取り跡を除く〉・点線＝その全局平均・青＝未確定の点。横 0〜170 手・縦 0〜170 点）</div>${spark(g)}
  <dl>${METRICS.map(x=>`<dt class="${x.key==cur?"on":""}">${x.name}</dt><dd class="${x.key==cur?"on":""}">${fmt(x.key,g[x.key])}</dd>`).join("")}</dl>
  <div class="pick" data-g="${g.game}">${["こういう碁がいい","ふつう","簡明すぎた"].map(t=>`<button aria-pressed="${picks[g.game]==t}" data-t="${t}">${t}</button>`).join("")}</div></section>`;}).join("");
}
document.getElementById("btns").innerHTML=METRICS.map(m=>`<button data-k="${m.key}">${m.name}</button>`).join("");
document.getElementById("btns").addEventListener("click",e=>{const b=e.target.closest("button"); if(b){cur=b.dataset.k; render();}});
document.getElementById("grid").addEventListener("click",e=>{const b=e.target.closest(".pick button"); if(!b)return; const g=b.parentNode.dataset.g;
  picks[g]=picks[g]==b.dataset.t?undefined:b.dataset.t; render();
  document.getElementById("out").value=GAMES.filter(x=>picks[x.game]).map(x=>x.label+" ("+x.game+"): "+picks[x.game]).join("\n");});
render();
</script></body></html>
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=os.path.join(HERE, "recon"))
    ap.add_argument("--out", default=os.path.join(HERE, "realgames-compare.html"))
    args = ap.parse_args()
    games = load(args.dir)
    rows, mean_opp = compute(games)
    metrics = [dict(key=k, name=n, desc=d, high=h) for k, n, d, h in METRICS]
    html = (
        PAGE.replace("__N__", str(len(rows)))
        .replace("__METRICS__", json.dumps(metrics, ensure_ascii=False))
        .replace("__SIGNED__", json.dumps(list(SIGNED)))
        .replace("__GAMES__", json.dumps(rows, ensure_ascii=False, separators=(",", ":")))
        .replace("__MEAN__", json.dumps(mean_opp, separators=(",", ":")))
    )
    open(args.out, "w", encoding="utf-8", newline="\n").write(html)
    print("wrote", args.out, "games", len(rows), "bytes", len(html.encode("utf-8")))
    cols = [k for k, _, _, _ in METRICS] + ["terr_nk8_x", "final_lead"]
    print("%-20s ai " % "game" + " ".join("%11s" % c for c in cols) + "   end: empties ai_terr opp_terr open")
    for r in sorted(rows, key=lambda r: r["terr_nk_x"]):
        e = r["end"]
        print("%-20s %s  " % (r["game"], r["ai"]) + " ".join("%11s" % r[c] for c in cols) + "   %3d %3d %3d %3d" % (e["empties"], e["ai_terr"], e["opp_terr"], e["open"]))

    def ranks(v):
        order = sorted(range(len(v)), key=lambda i: v[i])
        rk = [0] * len(v)
        for pos, i in enumerate(order):
            rk[i] = pos
        return rk

    def corr(a, b):
        ma, mb = st.mean(a), st.mean(b)
        sa = sum((x - ma) ** 2 for x in a) ** 0.5
        sb = sum((x - mb) ** 2 for x in b) ** 0.5
        return sum((x - ma) * (y - mb) for x, y in zip(a, b)) / (sa * sb) if sa and sb else float("nan")

    print("\nSpearman rank correlation with terr_nk_x:")
    base = ranks([r["terr_nk_x"] for r in rows])
    for c in cols[1:]:
        print("  %-12s %+.2f" % (c, corr(base, ranks([(r[c] if r[c] is not None else 999) for r in rows]))))


if __name__ == "__main__":
    main()
