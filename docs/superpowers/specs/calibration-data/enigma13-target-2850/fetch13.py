"""囲碁クエスト13路の公開対局を集める。1 本ずつ・4 秒間隔・403/429 で即停止（やり直さない）・名前は表示しない。
保存: quest/games.jsonl・lists.jsonl・misses.jsonl（アカウント名が入るので git・文書・ログに出さない）
usage: python fetch13.py <max-requests> <first-pass games/person> <second-pass games/person> seed...   (seed は強い順)"""
import collections, datetime, json, re, sys, time, urllib.error, urllib.request
from pathlib import Path

D = Path(__file__).parent / "quest"
UA, DELAY, RMIN = "kifu-study/0.1", 4.0, 2500
uid, gid = re.compile(r"[a-z0-9_]{1,32}"), re.compile(r"[a-z0-9]{6,24}")


class Stop(Exception):
    pass


last, nreq, MAXREQ = 0.0, 0, int(sys.argv[1])


def get(path):
    global last, nreq
    for wait in (10, 30, None):
        if nreq >= MAXREQ:
            raise Stop("request limit")
        time.sleep(max(0, DELAY - (time.monotonic() - last)))
        nreq += 1
        try:
            req = urllib.request.Request("http://questgames.net" + path, headers={"User-Agent": UA, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=20) as r:
                st, b = r.status, r.read(2_000_000)
        except urllib.error.HTTPError as e:
            st, b = e.code, b""
        except Exception:
            st, b = 0, b""
        last = time.monotonic()
        if st in (403, 429):
            raise Stop(f"HTTP {st}")
        if st == 200:
            try:
                return json.loads(b.decode("utf-8"))
            except ValueError:
                return None
        if st and st < 500:
            return None
        if wait is None:
            raise Stop("repeated failure")
        time.sleep(wait)


def rd(n):
    return [json.loads(x) for x in open(D / n, encoding="utf-8")] if (D / n).exists() else []


def ap(n, r):
    with open(D / n, "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n")


now = lambda: datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
have = {m["key"] for m in rd("misses.jsonl")}
lists = {r["user"]: r["body"] for r in rd("lists.jsonl")}
per = collections.Counter()


def note(b):
    have.add(b["id"])
    for p in b["players"]:
        if (p.get("oldR") or 0) >= RMIN:
            per[str(p["id"]).lower()] += 1


for r in rd("games.jsonl"):
    note(r["body"])
new = 0
try:
    for cap in (int(sys.argv[2]), int(sys.argv[3])):
        for s in sys.argv[4:]:
            if not uid.fullmatch(s) or s in have:
                continue
            if s not in lists:
                b = get(f"/games/go13/{s}.json")
                if b is None:
                    have.add(s)
                    ap("misses.jsonl", {"at": now(), "key": s})
                    continue
                lists[s] = b
                ap("lists.jsonl", {"at": now(), "user": s, "body": b})
            c = []
            for g in lists[s].get("games", []):
                ps = g.get("players") or []
                if len(ps) != 2 or not gid.fullmatch(str(g.get("id", ""))) or (g.get("length") or 0) < 25:
                    continue
                me = [p for p in ps if str(p.get("id", "")).lower() == s]
                op = [p for p in ps if str(p.get("id", "")).lower() != s]
                if me and op and (me[0].get("oldR") or 0) >= RMIN:
                    c.append((-(op[0].get("oldR") or 0), g["id"]))  # 相手の強い対局から
            for _, g in sorted(c):
                if per[s] >= cap:
                    break
                if g in have:
                    continue
                b = get(f"/game/{g}.json")
                if not b or "position" not in b:
                    have.add(g)
                    ap("misses.jsonl", {"at": now(), "key": g})
                    continue
                ap("games.jsonl", {"at": now(), "body": b})
                note(b)
                new += 1
                if new % 25 == 0:
                    print(f"{new} games, {nreq} requests, {len(per)} people >= {RMIN}", flush=True)
    print("finished all seeds")
except Stop as e:
    print("stopped:", e)
print(f"done: new={new} total={len(rd('games.jsonl'))} requests={nreq} lists={len(lists)}")
