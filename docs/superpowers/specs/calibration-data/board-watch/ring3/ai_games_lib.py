"""実戦ログから、その対局の本番の問い合わせに使ったルールとコミを読む"""
import collections, json, os, re


def rules_of(gid):
    c = collections.Counter()
    for l in open(os.path.expanduser(f"~/.katrain/logs/game_{gid}.log"), encoding="utf-8", errors="replace"):
        if l.startswith("Sending query") and '"boardXSize": 19' in l:
            m = re.match(r"Sending query \S+: (\{.*\})\s*$", l); q = json.loads(m[1]) if m else {}
            if 1000 <= q.get("priority", 0) < 2000 and len(q.get("moves", [])) >= 2: c[(json.dumps(q["rules"]), q["komi"])] += 1
    (ru, k), _ = c.most_common(1)[0]
    return json.loads(ru), k
