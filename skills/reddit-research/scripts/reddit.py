import argparse
import collections
import datetime
import gzip
import hashlib
import json
import math
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = "https://arctic-shift.photon-reddit.com"
UA = "reddit-research-skill/1.0"
CACHE = os.path.expanduser("~/.cache/reddit-research")
PACE = 1.5
POST_FIELDS = "id,title,selftext,num_comments,score,created_utc,link_flair_text,author,subreddit"
COMMENT_FIELDS = "id,body,score,created_utc,link_id,parent_id,author,subreddit"
SKIP_AUTHORS = {"AutoModerator", "[deleted]", None}

TAGS = {
    "ask": r"\bis there (?:an?|any) (?:app|tool|way|service|site|website|extension|plugin|program|software)\b"
           r"|\blooking for (?:an?|some) (?:app|tool|service|site|website|extension|plugin|program|software)\b"
           r"|\b(?:any|an?) (?:app|tool)s? (?:that|which|for)\b|\b(?:which|what) (?:app|tool)s?\b"
           r"|\bbest (?:app|tool)s? (?:for|to)\b|\brecommend(?:ation)?s? (?:for )?(?:an?|any) (?:app|tool)\b"
           r"|\bdoes (?:anyone|anybody) (?:know|use) (?:of )?(?:an?|any) (?:app|tool)\b",
    "switch": r"\bswitch(?:ed|ing)? (?:from|to|away|over)\b|\bmov(?:ed|ing) (?:from|away from|over to)\b"
              r"|\balternatives? (?:to|for)\b|\breplacement for\b|\bmigrat(?:e|ed|ing)\b|\bjump(?:ed)? ship\b"
              r"|\bditch(?:ed|ing)?\b|\bleaving\b|\bcancell?(?:ed|ing) my\b|\bgave up on\b",
    "pain": r"\bhate\b|\bfrustrat\w*|\bannoy\w*|\bdeal ?breaker\b|\bdoesn'?t work\b|\bstopped working\b"
            r"|\bkeeps? (?:crashing|breaking|forgetting|failing)\b|\bbuggy\b|\bunusable\b|\bwhy can'?t\b"
            r"|\bno way to\b|\bthere'?s no (?:way|option)\b|\blacks?\b|\bmissing\b|\bdrives me (?:crazy|nuts)\b",
    "wish": r"\bfeature request\b|\bwould love (?:it )?if\b|\bplease add\b|\bwish (?:it|they|there|the app)\b"
            r"|\bif only\b|\bi just want\b|\ball i want\b",
    "price": r"\bsubscriptions?\b|\btoo expensive\b|\bprice (?:hike|increase|change)\b|\boverpriced\b"
             r"|\blifetime (?:license|deal|purchase|plan)\b|\bone[- ]time (?:purchase|payment|fee)\b|\bpaywall\w*"
             r"|\bfree (?:tier|plan|version)\b|\bworth (?:paying|the money|the price)\b|\bper month\b|\b\$\d+(?:\.\d\d)?/(?:mo|month|yr|year)\b",
}


def die(msg):
    print(msg, file=sys.stderr)
    sys.exit(1)


_last = [0.0]


OFFLINE = {521, 522, 523, 525, 530}


def get(path, fresh=False, ttl=86400, tries=6, **params):
    params = {k: v for k, v in params.items() if v is not None}
    url = BASE + path + "?" + urllib.parse.urlencode(params)
    os.makedirs(CACHE, exist_ok=True)
    cp = os.path.join(CACHE, hashlib.md5(url.encode()).hexdigest() + ".json")
    if not fresh and os.path.exists(cp) and time.time() - os.path.getmtime(cp) < ttl:
        with open(cp) as f:
            return json.load(f)
    body = {"error": "no response"}
    offline = 0
    for attempt in range(tries):
        wait = PACE - (time.time() - _last[0])
        if wait > 0:
            time.sleep(wait)
        _last[0] = time.time()
        code = 200
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Encoding": "gzip"})
            with urllib.request.urlopen(req, timeout=90) as r:
                raw = r.read()
        except urllib.error.HTTPError as e:
            code, raw = e.code, e.read()
        except Exception as e:
            body = {"error": str(e)}
            time.sleep(5 * (attempt + 1))
            continue
        if raw[:2] == b"\x1f\x8b":
            raw = gzip.decompress(raw)
        try:
            body = json.loads(raw)
        except ValueError:
            body = {"error": f"HTTP {code}, not JSON"}
        err = str(body.get("error") or "") if isinstance(body, dict) else ""
        if code in OFFLINE:
            offline += 1
            if offline >= 3:
                die(f"Arctic Shift is offline (HTTP {code}). Check https://status.arctic-shift.photon-reddit.com and try again later. Cached data in runs/ is untouched.")
            time.sleep(15)
            continue
        if code == 429 or "timeout" in err.lower() or code >= 500:
            pause = 8 * (attempt + 1)
            print(f"  archive busy ({code} {err or 'error'}), waiting {pause}s", file=sys.stderr)
            time.sleep(pause)
            continue
        if code == 200 and not err:
            with open(cp, "w") as f:
                json.dump(body, f)
        return body
    return body


def day(ts):
    return datetime.datetime.fromtimestamp(int(ts), datetime.timezone.utc).strftime("%Y-%m-%d")


def month(ts):
    return day(ts)[:7]


def post_link(p):
    return f"https://www.reddit.com/r/{p['subreddit']}/comments/{p['id']}/"


def comment_link(c):
    return f"https://www.reddit.com/r/{c['subreddit']}/comments/{c['link_id'].split('_')[-1]}/_/{c['id']}/"


def sub_info(names):
    out = {}
    for n in names:
        r = get("/api/subreddits/search", subreddit=n.removeprefix("r/"))
        if r.get("error"):
            print(f"  r/{n}: {r['error']}", file=sys.stderr)
        d = (r.get("data") or [None])[0]
        if d:
            out[d["display_name"]] = {
                "members": d.get("subscribers") or 0,
                "about": " ".join((d.get("public_description") or "").split())[:160],
            }
    return out


def cmd_subs(a):
    seen = {}
    for w in a.words:
        for d in get("/api/subreddits/search", subreddit_prefix=w, limit=25, min_subscribers=a.min).get("data") or []:
            seen[d["display_name"]] = (d.get("subscribers") or 0, " ".join((d.get("public_description") or "").split())[:120])
    for name, (m, about) in sorted(seen.items(), key=lambda x: -x[1][0]):
        print(f"r/{name:<28} {m:>10,}  {about}")
    if not seen:
        print("no subreddits found with those name prefixes")


def cmd_info(a):
    for name, d in sub_info(a.subs).items():
        print(f"r/{name:<28} {d['members']:>10,}  {d['about']}")


def cmd_neighbors(a):
    posts = get("/api/posts/search", subreddit=a.seed, limit=100, sort="desc", fields="author").get("data") or []
    authors = [x for x in dict.fromkeys(p["author"] for p in posts) if x not in SKIP_AUTHORS][: a.authors]
    print(f"checking where {len(authors)} recent r/{a.seed} posters also post (about {int(len(authors) * PACE)}s)", file=sys.stderr)
    cnt = collections.Counter()
    for au in authors:
        for d in get("/api/users/interactions/subreddits", author=au, limit=40, tries=2).get("data") or []:
            s = d["subreddit"]
            if s.lower() != a.seed.lower() and not s.lower().startswith("u_"):
                cnt[s] += 1
    cand = [s for s, c in cnt.most_common(40) if c >= 3]
    meta = sub_info(cand)
    rows = []
    for s in cand:
        m = (meta.get(s) or {}).get("members") or 0
        if 500 <= m <= 3_000_000:
            rows.append((s, cnt[s], m, cnt[s] / math.log10(m + 10), (meta.get(s) or {}).get("about", "")))
    rows.sort(key=lambda r: -r[3])
    print(f"{'subreddit':<30} {'shared':>6} {'members':>10}  about")
    for s, c, m, _, about in rows:
        print(f"r/{s:<28} {c:>6} {m:>10,}  {about[:90]}")


def walk(path, sub, after, before, cap, fields):
    rows, cursor = [], before
    while len(rows) < cap:
        q = dict(subreddit=sub, after=after, limit=100, sort="desc", fields=fields)
        if cursor:
            q["before"] = cursor
        r = get(path, **q)
        if r.get("error"):
            return rows[:cap], r["error"]
        page = r.get("data") or []
        if not page:
            break
        rows += page
        cursor = min(int(p["created_utc"]) for p in page)
        if len(page) < 100:
            break
    return rows[:cap], None


def windows(months, n):
    now = int(time.time())
    span = months * 30 * 86400 // n
    return [(now - (i + 1) * span, now - i * span) for i in range(n)]


def cmd_harvest(a):
    base = os.path.join("runs", a.run)
    for sub in a.subs:
        sub = sub.removeprefix("r/")
        for kind, path, fields, cap in (
            ("posts", "/api/posts/search", POST_FIELDS, a.posts),
            ("comments", "/api/comments/search", COMMENT_FIELDS, a.comments),
        ):
            if cap <= 0:
                continue
            os.makedirs(os.path.join(base, kind), exist_ok=True)
            out = os.path.join(base, kind, sub.lower() + ".jsonl")
            if os.path.exists(out) and not a.fresh:
                print(f"r/{sub} {kind}: already harvested ({sum(1 for _ in open(out))}), use --fresh to redo")
                continue
            wins = windows(a.months, a.windows)
            per = max(1, cap // len(wins))
            rows, failed = {}, []
            for lo, hi in wins:
                got, err = walk(path, sub, lo, hi, per, fields)
                if err:
                    failed.append(f"{day(lo)}..{day(hi)}: {err}")
                for x in got:
                    if x.get("author") not in SKIP_AUTHORS:
                        rows[x["id"]] = x
            if failed:
                print(f"r/{sub} {kind}: {len(failed)} of {len(wins)} windows incomplete, rerun with --fresh later", file=sys.stderr)
                for w in failed:
                    print(f"    {w}", file=sys.stderr)
            with open(out, "w") as f:
                for x in sorted(rows.values(), key=lambda x: -int(x["created_utc"])):
                    f.write(json.dumps(x) + "\n")
            span = ""
            if rows:
                ts = [int(x["created_utc"]) for x in rows.values()]
                span = f", {day(min(ts))} to {day(max(ts))}"
            print(f"r/{sub} {kind}: {len(rows)}{span}")


def load(run, kind):
    d = os.path.join("runs", run, kind)
    if not os.path.isdir(d):
        return []
    rows = []
    for fn in sorted(os.listdir(d)):
        if fn.endswith(".jsonl"):
            with open(os.path.join(d, fn)) as f:
                rows += [json.loads(line) for line in f if line.strip()]
    return rows


def snippet(text, m, width=220):
    s = max(0, m.start() - width // 2)
    e = min(len(text), m.end() + width // 2)
    out = " ".join(text[s:e].split())
    return ("..." if s else "") + out + ("..." if e < len(text) else "")


def cmd_scan(a):
    posts, comments = load(a.run, "posts"), load(a.run, "comments")
    if not posts and not comments:
        die(f"nothing in runs/{a.run}; run harvest first")
    rx = {k: re.compile(v, re.I) for k, v in TAGS.items()}
    for t in a.terms or []:
        flags = 0 if t != t.lower() else re.I
        rx["term:" + t] = re.compile(r"(?<![\w-])" + re.escape(t) + r"(?![\w-])", flags)
    for i, g in enumerate(a.grep or []):
        rx[f"grep{i + 1}"] = re.compile(g, re.I)
    if a.only:
        keep = set(a.only)
        rx = {k: v for k, v in rx.items() if k in keep or k.split(":")[0] in keep}

    items = []
    for p in posts:
        items.append(("post", p, (p.get("title") or "") + "\n" + (p.get("selftext") or ""), post_link(p), p.get("title") or ""))
    for c in comments:
        items.append(("comment", c, c.get("body") or "", comment_link(c), ""))

    hits = collections.defaultdict(list)
    per_sub = collections.defaultdict(lambda: collections.Counter())
    per_month = collections.defaultdict(lambda: collections.Counter())
    for kind, x, text, link, title in items:
        sub = x["subreddit"]
        per_sub[sub]["_" + kind] += 1
        for tag, r in rx.items():
            m = r.search(text)
            if not m:
                continue
            per_sub[sub][tag] += 1
            per_month[month(x["created_utc"])][tag] += 1
            weight = math.log2(2 + (x.get("num_comments") or 0) + max(0, x.get("score") or 0))
            hits[tag].append({
                "tag": tag, "kind": kind, "sub": sub, "date": day(x["created_utc"]),
                "score": x.get("score"), "comments": x.get("num_comments"), "rank": round(weight, 2),
                "title": title, "match": snippet(text, m), "link": link, "id": x["id"],
            })

    out_dir = os.path.join("runs", a.run)
    with open(os.path.join(out_dir, "hits.jsonl"), "w") as f:
        for tag in hits:
            for h in hits[tag]:
                f.write(json.dumps(h) + "\n")

    tags = list(rx)
    lines = [f"# Scan of runs/{a.run}", "",
             f"{len(posts)} posts and {len(comments)} comments from {len(per_sub)} subreddits. "
             f"Data: Arctic Shift archive of Reddit. Scanned {datetime.date.today()}.", "",
             "## Hits per subreddit", "",
             "| subreddit | posts | comments | " + " | ".join(tags) + " |",
             "|---|---:|---:|" + "---:|" * len(tags)]
    for sub, c in sorted(per_sub.items(), key=lambda kv: -(kv[1]["_post"] + kv[1]["_comment"])):
        n = c["_post"] + c["_comment"] or 1
        cells = [f"{c[t]} ({100 * c[t] / n:.1f}%)" if c[t] else "0" for t in tags]
        lines.append(f"| r/{sub} | {c['_post']} | {c['_comment']} | " + " | ".join(cells) + " |")
    lines += ["", "## Hits per month", "", "| month | " + " | ".join(tags) + " |", "|---|" + "---:|" * len(tags)]
    for mo in sorted(per_month):
        lines.append(f"| {mo} | " + " | ".join(str(per_month[mo][t]) for t in tags) + " |")
    for tag in tags:
        top = sorted(hits[tag], key=lambda h: -h["rank"])[: a.top]
        lines += ["", f"## {tag} ({len(hits[tag])} hits, top {len(top)})", ""]
        for h in top:
            head = f"**{h['title']}**" if h["title"] else "comment"
            stats = f"{h['score']} pts" + (f", {h['comments']} comments" if h["kind"] == "post" else "")
            lines.append(f"- {head} r/{h['sub']}, {h['date']}, {stats}. [link]({h['link']})")
            lines.append(f"  > {h['match']}")
    report = os.path.join(out_dir, "scan.md")
    with open(report, "w") as f:
        f.write("\n".join(lines) + "\n")
    print(f"wrote {report} and {os.path.join(out_dir, 'hits.jsonl')}")
    for tag in tags:
        print(f"  {tag}: {len(hits[tag])}")


def flatten(nodes, depth=0, out=None):
    out = [] if out is None else out
    for n in sorted(nodes or [], key=lambda n: -((n.get("data") or {}).get("score") or 0)):
        if n.get("kind") != "t1":
            continue
        d = n["data"]
        out.append((depth, d))
        replies = d.get("replies")
        if isinstance(replies, dict):
            replies = (replies.get("data") or {}).get("children")
        flatten(replies, depth + 1, out)
    return out


def cmd_thread(a):
    pid = a.id.split("_")[-1]
    m = re.search(r"/comments/([a-z0-9]+)", a.id)
    if m:
        pid = m.group(1)
    post = (get("/api/posts/ids", ids=pid, fields=POST_FIELDS).get("data") or [None])[0]
    if not post:
        die(f"post {pid} not found in the archive")
    tree = get("/api/comments/tree", link_id="t3_" + pid, limit=a.limit, start_breadth=50, start_depth=10).get("data") or []
    rows = flatten(tree)
    lines = [f"# {post['title']}", "",
             f"r/{post['subreddit']}, {day(post['created_utc'])}, {post.get('score')} pts, "
             f"{post.get('num_comments')} comments. {post_link(post)}", ""]
    if post.get("selftext"):
        lines += [post["selftext"].strip(), ""]
    lines += [f"## Comments ({len(rows)} loaded, sorted by score within each level)", ""]
    for depth, d in rows:
        if d.get("author") in SKIP_AUTHORS:
            continue
        body = " ".join((d.get("body") or "").split())
        lines.append(f"{'  ' * depth}- [{d.get('score')}] {body}")
    text = "\n".join(lines) + "\n"
    if a.run:
        d = os.path.join("runs", a.run, "threads")
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, pid + ".md")
        with open(path, "w") as f:
            f.write(text)
        print(f"wrote {path} ({len(rows)} comments)")
    else:
        print(text)


def cmd_trend(a):
    after = (datetime.date.today().replace(day=1) - datetime.timedelta(days=30 * a.months)).isoformat()
    for sub in a.subs:
        sub = sub.removeprefix("r/")
        series = {}
        for kind in ("posts", "comments"):
            r = get(f"/api/time_series", key=f"r/{sub}/{kind}/count", precision="month", after=after)
            series[kind] = {month(p["date"]): int(p["value"]) for p in r.get("data") or []}
        months = sorted(set(series["posts"]) | set(series["comments"]))
        if not months:
            print(f"r/{sub}: no data")
            continue
        full = months[:-1] if len(months) > 1 else months
        print(f"r/{sub}  (last month {months[-1]} is partial and left out of the change)")
        print(f"  {'month':<8} {'posts':>7} {'comments':>9}")
        for mo in months:
            print(f"  {mo:<8} {series['posts'].get(mo, 0):>7,} {series['comments'].get(mo, 0):>9,}")
        if len(full) >= 15:
            recent, prior = full[-3:], full[-15:-12]
            for kind in ("posts", "comments"):
                r3 = sum(series[kind].get(m, 0) for m in recent)
                p3 = sum(series[kind].get(m, 0) for m in prior)
                if p3:
                    print(f"  {kind}: {recent[0]}..{recent[-1]} vs a year earlier: {100 * (r3 - p3) / p3:+.0f}% ({p3:,} to {r3:,})")
        print()


def main():
    p = argparse.ArgumentParser(prog="reddit.py", description="Reddit research through the Arctic Shift archive. One request at a time, cached for a day in ~/.cache/reddit-research.")
    sp = p.add_subparsers(dest="cmd", required=True)

    s = sp.add_parser("subs", help="find subreddits whose name starts with each word")
    s.add_argument("words", nargs="+")
    s.add_argument("--min", type=int, default=1000, help="minimum members (default 1000)")
    s.set_defaults(fn=cmd_subs)

    s = sp.add_parser("info", help="size and description of subreddits")
    s.add_argument("subs", nargs="+")
    s.set_defaults(fn=cmd_info)

    s = sp.add_parser("neighbors", help="subreddits where a sub's recent posters also post (slow, about 1 minute)")
    s.add_argument("seed")
    s.add_argument("--authors", type=int, default=50)
    s.set_defaults(fn=cmd_neighbors)

    s = sp.add_parser("harvest", help="pull posts (and optionally comments) spread evenly over a period into runs/RUN/")
    s.add_argument("run")
    s.add_argument("subs", nargs="+")
    s.add_argument("--months", type=int, default=12)
    s.add_argument("--windows", type=int, default=12, help="time slices, each gets an equal share of the cap")
    s.add_argument("--posts", type=int, default=1200, help="max posts per sub (default 1200)")
    s.add_argument("--comments", type=int, default=0, help="max comments per sub (default 0)")
    s.add_argument("--fresh", action="store_true")
    s.set_defaults(fn=cmd_harvest)

    s = sp.add_parser("scan", help="tag harvested posts and comments, write runs/RUN/scan.md and hits.jsonl")
    s.add_argument("run")
    s.add_argument("--terms", nargs="*", help="product or competitor names; a term with a capital letter matches case-sensitively")
    s.add_argument("--grep", nargs="*", help="extra regexes, case-insensitive")
    s.add_argument("--only", nargs="*", help="limit to these tags: ask switch pain wish price term grep1 ...")
    s.add_argument("--top", type=int, default=15, help="examples per tag in scan.md")
    s.set_defaults(fn=cmd_scan)

    s = sp.add_parser("thread", help="a post and its full comment tree as markdown")
    s.add_argument("id", help="post id, t3_ id, or reddit URL")
    s.add_argument("--run", help="save to runs/RUN/threads/ID.md instead of printing")
    s.add_argument("--limit", type=int, default=2000)
    s.set_defaults(fn=cmd_thread)

    s = sp.add_parser("trend", help="monthly post and comment counts, with change against a year earlier")
    s.add_argument("subs", nargs="+")
    s.add_argument("--months", type=int, default=24)
    s.set_defaults(fn=cmd_trend)

    a = p.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
