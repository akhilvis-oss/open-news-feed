#!/usr/bin/env python3
"""Pull RSS feeds + Google News topic searches, build docs/feed.json.

Runs hourly on GitHub Actions. Safe to run locally:  python scripts/fetch.py
"""
import calendar, hashlib, html, json, os, re, socket, sys, time, urllib.parse, urllib.request
from email.utils import parsedate_to_datetime
from pathlib import Path

import feedparser
import yaml
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ai, articles  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "feed.json"
CACHE = ROOT / "data" / "summaries.json"
AUDIT = ROOT / "data" / "audit.json"
NL_CACHE = ROOT / "data" / "newsletters.json"
UA = "Mozilla/5.0 (OpenNewsFeed; personal use)"
socket.setdefaulttimeout(20)


GNEWS = {"region": "US", "language": "en"}  # set from settings.google_news in config.yaml


def gnews_url(q):
    q = urllib.parse.quote(f"{q} when:2d")
    lang, reg = GNEWS["language"], GNEWS["region"].upper()
    return f"https://news.google.com/rss/search?q={q}&hl={lang}-{reg}&gl={reg}&ceid={reg}:{lang}"


def clean_text(raw):
    t = re.sub(r"<[^>]+>", " ", raw or "")
    t = html.unescape(t)
    t = re.sub(r"\s+", " ", t).strip()
    # common feed junk
    t = re.sub(r"(The post .* appeared first on .*|Continue reading.*|Read more.*)$", "", t, flags=re.I).strip()
    return t


def shorten(text, words):
    w = text.split()
    if len(w) <= words:
        return text
    cut = " ".join(w[:words])
    # end at last full sentence if it keeps at least 60% of the length
    m = max(cut.rfind(". "), cut.rfind("? "), cut.rfind("! "))
    if m > len(cut) * 0.6:
        return cut[: m + 1]
    return cut.rstrip(",;:") + "…"


def find_image(e):
    for key in ("media_content", "media_thumbnail"):
        for m in e.get(key, []) or []:
            if m.get("url"):
                return m["url"]
    for l in e.get("links", []) or []:
        if l.get("type", "").startswith("image") and l.get("href"):
            return l["href"]
    for enc in e.get("enclosures", []) or []:
        if enc.get("type", "").startswith("image") and enc.get("href"):
            return enc["href"]
    raw = (e.get("summary") or "") + " ".join(c.get("value", "") for c in e.get("content", []) or [])
    m = re.search(r'<img[^>]+src=["\']([^"\']+)', raw)
    return m.group(1) if m else ""


def when(e):
    for k in ("published_parsed", "updated_parsed"):
        if e.get(k):
            return int(calendar.timegm(e[k]))  # struct is UTC
    for k in ("published", "updated"):
        if e.get(k):
            try:
                return int(parsedate_to_datetime(e[k]).timestamp())
            except Exception:
                pass
    return int(time.time())


NAMES = {  # short names shown on cards (by website)
    "thehindu.com": "The Hindu", "livelaw.in": "LiveLaw", "barandbench.com": "Bar & Bench",
    "indianexpress.com": "Indian Express", "economictimes.indiatimes.com": "Economic Times",
    "cnbctv18.com": "CNBC-TV18", "deccanherald.com": "Deccan Herald", "techcrunch.com": "TechCrunch",
    "wired.com": "WIRED", "bbc.co.uk": "BBC Sport", "bbci.co.uk": "BBC Sport", "espn.com": "ESPN",
    "livemint.com": "Mint", "theverge.com": "The Verge", "tennismajors.com": "Tennis Majors",
    "tennis365.com": "Tennis365",
}


def friendly(url, fallback):
    host = urllib.parse.urlparse(url).netloc.lower()
    for dom, name in NAMES.items():
        if host == dom or host.endswith("." + dom):
            return name
    # "Long tagline | Site" -> "Site"
    for sep in (" | ", " - ", " – "):
        if sep in fallback:
            fallback = fallback.split(sep)[-1]
    return fallback.strip()[:40]


STOP = set("a an the of to in on for and or is are was be by with at from as its it this that after over says said will new".split())


def words(t):
    return {w for w in re.sub(r"[^a-z0-9 ]", " ", t.lower()).split() if w not in STOP and len(w) > 1}


def similar(a, b):
    """Two headlines are the same story if most of their key words match."""
    if not a or not b:
        return False
    common = len(a & b)
    return common / len(a | b) >= 0.6 or (common >= 4 and common / min(len(a), len(b)) >= 0.8)


def parse_feed(url, is_topic):
    d = feedparser.parse(url, agent=UA)
    if d.bozo and not d.entries:
        raise RuntimeError(str(d.get("bozo_exception", "unreadable feed"))[:120])
    feed_name = friendly(url, clean_text(d.feed.get("title", "")) or urllib.parse.urlparse(url).netloc)
    out = []
    for e in d.entries:
        title = clean_text(e.get("title", ""))
        link = e.get("link", "")
        if not title or not link:
            continue
        source = feed_name
        if is_topic:  # Google News: "Headline - Source"
            src = (e.get("source") or {}).get("title")
            if " - " in title:
                title, tail = title.rsplit(" - ", 1)
                src = src or tail
            source = src or "Google News"
            body = ""  # Google News descriptions are just link lists
        else:
            body = clean_text(e.get("summary") or "")
            if len(body.split()) < 15 and e.get("content"):
                body = clean_text(e["content"][0].get("value", ""))
            if body.lower().startswith(title.lower()[:40]):
                body = body[len(title):].strip(" -:|")
        out.append({
            "id": hashlib.sha1(link.encode()).hexdigest()[:12],
            "title": title, "link": link, "source": source,
            "ts": when(e), "img": find_image(e), "text": body,
        })
    return feed_name, out


X_STATE = ROOT / "data" / "x_state.json"


def x_get(path, token):
    req = urllib.request.Request("https://api.x.com/2/" + path, headers={"Authorization": f"Bearer {token}", "User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def fetch_x(handles, cfg, state, budget):
    """New posts from X accounts. Paid API: only fetches posts newer than last run (since_id).
    Returns (entries, error). budget = dict with 'left' posts allowed this run."""
    token = os.environ.get("X_BEARER_TOKEN")
    if not token:
        return [], "no X_BEARER_TOKEN secret (X sources skipped)"
    ids = state.setdefault("ids", {})
    need = [h for h in handles if h.lower() not in ids]
    if need:  # user lookup is cached forever, so this costs once per handle
        d = x_get("users/by?usernames=" + ",".join(need), token)
        for u in d.get("data", []):
            ids[u["username"].lower()] = u["id"]
    out = []
    for h in handles:
        uid = ids.get(h.lower())
        if not uid or budget["left"] <= 0:
            continue
        q = {"max_results": str(max(5, min(10, budget["left"]))), "exclude": "replies,retweets",
             "tweet.fields": "created_at", "expansions": "attachments.media_keys",
             "media.fields": "url,preview_image_url"}
        since = state.setdefault("since", {}).get(uid)
        if since:
            q["since_id"] = since
        else:  # first run for this account: only last day
            q["start_time"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 86400))
        d = x_get(f"users/{uid}/tweets?" + urllib.parse.urlencode(q), token)
        media = {m["media_key"]: m.get("url") or m.get("preview_image_url") for m in d.get("includes", {}).get("media", [])}
        posts = d.get("data", [])
        budget["left"] -= len(posts)
        if posts:
            state["since"][uid] = posts[0]["id"]
        for p in posts:
            text = html.unescape(re.sub(r"https://t\.co/\S+$", "", p["text"]).strip())
            first = re.split(r"(?<=[.!?])\s|\n", text, 1)[0]
            title = first if len(first) <= 110 else shorten(first, 16)
            keys = (p.get("attachments") or {}).get("media_keys", [])
            ts = calendar.timegm(time.strptime(p["created_at"][:19], "%Y-%m-%dT%H:%M:%S"))
            out.append({"id": "x" + p["id"], "title": title, "link": f"https://x.com/{h}/status/{p['id']}",
                        "source": f"@{h} on X", "ts": ts, "img": media.get(keys[0], "") if keys else "",
                        "text": text if text != title else "", "x": True})
    return out, None


STALE_DAYS = 3


def is_stale(page_date, feed_ts):
    """True when the article page says it was published well before the date the feed gave it."""
    try:
        pub = calendar.timegm(time.strptime(page_date[:10], "%Y-%m-%d"))
    except Exception:
        return False
    return feed_ts - pub > STALE_DAYS * 86400


def enrich(items, cfg, cache, audit):
    """Full-article AI summaries for stories not done before. Returns number of new summaries."""
    if not cfg.get("ai_summaries") or not ai.available():
        return 0
    model, words = cfg.get("ai_model", "claude-haiku-5-5"), int(cfg["summary_words"])
    err = ai.warm_up(model)
    if err:
        print(f"  (!) Could not sign in to Anthropic - skipping AI summaries this run: {err}")
        return 0
    todo = [i for i in items if i["id"] not in cache and not i.get("x") and not i.get("nl")]
    todo = todo[: int(cfg.get("ai_max_per_run", 150))]

    def work(it):
        try:
            text, url, img = articles.article_text(it["link"], it["title"])
            pd = articles.PAGE_DATE.get(it["link"])
            if pd and is_stale(pd, it["ts"]):  # an old story re-posted with a fresh date
                return it, {"s": None, "st": "stale:" + pd, "stale": pd, "url": url, "img": img}, ""
            if not text:  # fall back to the feed's own text if it is substantial
                ft = it.get("text", "")
                text = ft if len(ft.split()) >= 60 else ""
            if not text:
                why = articles.LAST_REASON.get(it["link"], "feed-text-too-short")
                return it, {"s": None, "st": "no-article-text:" + why, "url": url, "img": img}, ""
            summ, st = ai.summarize_article(model, it["title"], it["source"], text, words)
            return it, {"s": summ, "st": st, "url": url, "img": img}, text
        except Exception as ex:
            return it, {"s": None, "st": "error: " + str(ex)[:80]}, ""

    made, stats, auth_error = 0, {}, False
    with ThreadPoolExecutor(max_workers=int(cfg.get("ai_parallel", 6))) as pool:
        for it, res, text in pool.map(work, todo):
            st = res["st"]
            if "authentication" in st.lower() or "401" in st:
                auth_error = True
                continue  # don't cache: retry next run once the key is fixed
            res["t"] = int(time.time())
            if st.startswith("error") or "fetch-" in st or "google-link" in st:
                stats[st.split("(")[0][:60]] = stats.get(st.split("(")[0][:60], 0) + 1
                continue  # temporary problem: try again next hour
            cache[it["id"]] = res
            key = st if st.startswith("no-article-text") else st.split(":")[0]
            stats[key] = stats.get(key, 0) + 1
            made += bool(res.get("s"))
            if res.get("s") or text:
                audit.append({"id": it["id"], "title": it["title"], "source": it["source"],
                              "url": res.get("url") or it["link"], "status": st,
                              "summary": res.get("s"), "article": text})
    for d in ai.DEBUG:
        print("  AI debug:", d)
    for d in sorted(set(articles.DECODE_ERRORS))[:3]:
        print("  Google link decode problem:", d)
    print(f"  AI summaries: {stats}" + ("  (!) authentication failed - check the Anthropic key / federation" if auth_error else ""))
    return made


def gmail_link(user, msgid):
    return f"https://mail.google.com/mail/u/{urllib.parse.quote(user or '0')}/#search/rfc822msgid%3A" + \
        urllib.parse.quote(msgid.strip().strip("<>"))


def newsletter_items(nl_cfg, cfg, status, now):
    """Stories from the newsletter label. Each email is processed once and cached."""
    import newsletters
    name = nl_cfg.get("name", "Newsletters")
    user, pw = os.environ.get("NEWS_GMAIL_USER"), os.environ.get("NEWS_GMAIL_APP_PASSWORD")
    cache = {}
    if NL_CACHE.exists():
        try:
            cache = json.loads(NL_CACHE.read_text())
        except Exception:
            pass
    if not user or not pw:
        status.append({"cat": name, "source": "Gmail newsletters", "ok": False,
                       "error": "NEWS_GMAIL_USER / NEWS_GMAIL_APP_PASSWORD secrets not set yet"})
    else:
        try:
            new = 0
            model, words = cfg.get("ai_model", "claude-haiku-5-5"), int(cfg["summary_words"])
            use_ai = bool(ai.available() and cfg.get("ai_summaries")) and not ai.warm_up(model)
            if use_ai:  # whole-email cards were made without AI (or by the old fallback): redo them
                cache = {k: v for k, v in cache.items() if not any(st.get("whole") for st in v["stories"])}
            for m in newsletters.fetch(user, pw, nl_cfg.get("label", "Newsletters"), since_days=2):
                if m["msgid"] in cache and (cache[m["msgid"]]["stories"] or cache[m["msgid"]].get("tries", 1) >= 2):
                    continue  # emails that gave no stories get one retry
                if use_ai:  # receipts, welcome-only or ad emails come back as [] and are skipped
                    stories = ai.split_newsletter(model, m["sender"], m["subject"], m["text"], m["links"], words)
                else:  # no AI: one card for the whole email
                    stories = [{"headline": m["subject"], "summary": shorten(m["text"], words), "url": "", "whole": True}]
                cache[m["msgid"]] = {"sender": m["sender"], "subject": m["subject"], "ts": m["ts"],
                                     "t": now, "stories": stories, "gmail": gmail_link(user, m["msgid"]),
                                     "tries": cache.get(m["msgid"], {}).get("tries", 0) + 1}
                new += 1
            status.append({"cat": name, "source": f"Gmail label: {nl_cfg.get('label', 'Newsletters')}",
                           "name": "Gmail newsletters", "ok": True, "count": new})
            print(f"OK  [{name}] Gmail -> {new} new emails")
        except Exception as ex:
            status.append({"cat": name, "source": "Gmail newsletters", "ok": False, "error": str(ex)[:150]})
            print(f"ERR [{name}] Gmail -> {ex}")
    max_age = int(nl_cfg.get("max_age_hours", 48)) * 3600
    cache = {k: v for k, v in cache.items() if now - v["ts"] < 4 * 86400}
    NL_CACHE.parent.mkdir(exist_ok=True)
    NL_CACHE.write_text(json.dumps(cache))
    out = []
    for msgid, e in cache.items():
        if now - e["ts"] > max_age:
            continue
        for k, st in enumerate(e["stories"]):
            out.append({"id": "n" + hashlib.sha1(f"{msgid}|{k}".encode()).hexdigest()[:11],
                        "title": st["headline"], "summary": st["summary"], "link": st["url"] or e["gmail"],
                        "source": e["sender"], "ts": e["ts"] - k, "img": "", "cats": [name],
                        "ai": not st.get("whole"), "nl": True, "text": "", "via_email": not st["url"]})
    return name, out


def run_plugin(name, opts):
    """Load sources/<name>.py and call its fetch(options). Each story needs title, link, ts (unix seconds);
    optional: text, source, img. Keys and passwords come from environment variables, never from config."""
    import importlib
    if not re.fullmatch(r"[a-z0-9_]+", name):
        raise ValueError("plugin names use a-z, 0-9 and _ only")
    sys.path.insert(0, str(ROOT))
    mod = importlib.import_module("sources." + name)
    out = []
    for e in mod.fetch(dict(opts)) or []:
        if not e.get("title") or not e.get("link"):
            continue
        out.append({"id": hashlib.sha1(e["link"].encode()).hexdigest()[:12], "title": clean_text(e["title"]),
                    "link": e["link"], "source": e.get("source") or name, "ts": int(e.get("ts") or time.time()),
                    "img": e.get("img", ""), "text": clean_text(e.get("text", ""))})
    return out


def main():
    cfg_all = yaml.safe_load((ROOT / "config.yaml").read_text())
    GNEWS.update({k: str(v) for k, v in ((cfg_all.get("settings") or {}).get("google_news") or {}).items() if k in GNEWS})
    cfg = cfg_all.get("settings", {})
    cfg.setdefault("summary_words", 60)
    max_age = int(cfg.get("max_age_hours", 36)) * 3600
    per_cat = int(cfg.get("max_per_category", 40))
    now = int(time.time())

    fresh_min = int(os.environ.get("SKIP_IF_FRESH_MIN", "0") or 0)
    if fresh_min and OUT.exists():
        try:
            age = now - json.loads(OUT.read_text()).get("generated", 0)
            if age < fresh_min * 60:
                print(f"News is only {age // 60} min old - backup run not needed.")
                return
        except Exception:
            pass

    prev = {}
    if OUT.exists():
        try:
            for it in json.loads(OUT.read_text()).get("items", []):
                prev[it["id"]] = it
        except Exception:
            pass

    xstate = {}
    if X_STATE.exists():
        try:
            xstate = json.loads(X_STATE.read_text())
        except Exception:
            pass
    xbudget = {"left": int(cfg.get("x_max_posts_per_run", 60))}

    items, status, cat_names = {}, [], []
    fetched = set()  # every story seen this run, even ones filtered out
    for cat in cfg_all.get("categories", []):
        name = cat["name"]
        cat_names.append(name)
        handles = [h.lstrip("@") for h in cat.get("x_accounts", []) or []]
        if handles:
            try:
                xs, err = fetch_x(handles, cfg, xstate, xbudget)
                for e in xs:
                    e["cats"] = [name]
                    items.setdefault(e["id"], e)
                status.append({"cat": name, "source": "X: " + ", ".join("@" + h for h in handles),
                               "ok": err is None, "count": len(xs), **({"error": err} if err else {})})
            except Exception as ex:
                status.append({"cat": name, "source": "X accounts", "ok": False, "error": str(ex)[:150]})
            print(("OK  " if status[-1]["ok"] else "ERR ") + f"[{name}] {status[-1]['source']} -> {status[-1].get('error') or status[-1]['count']}")
        only = [w.lower() for w in cat.get("only_if", []) or []]
        skip = [w.lower() for w in cat.get("skip_if", []) or []]  # drop stories whose headline has these
        sources = []
        for f in cat.get("feeds", []) or []:  # a feed is a link, or {url:..., only_if:[...]}
            if isinstance(f, dict):
                sources.append((f["url"], False, [w.lower() for w in f.get("only_if", []) or []]))
            else:
                sources.append((f, False, []))
        for t in cat.get("topics", []) or []:  # a topic is a search, or {search:..., only_if:[...]}
            if isinstance(t, dict):
                sources.append((gnews_url(t["search"]), True, [w.lower() for w in t.get("only_if", []) or []]))
            else:
                sources.append((gnews_url(t), True, []))
        for p in cat.get("plugins", []) or []:  # your own Python source: sources/<name>.py (see sources/README.md)
            pname = p["plugin"] if isinstance(p, dict) else p
            opts = p if isinstance(p, dict) else {}
            try:
                got = run_plugin(pname, opts)
                kept = 0
                for e in got:
                    fetched.add(e["id"])
                    if now - e["ts"] > max_age or e["id"] in items:
                        continue
                    e["cats"] = [name]
                    items[e["id"]] = e
                    kept += 1
                status.append({"cat": name, "source": "plugin: " + pname, "ok": True, "count": kept})
            except Exception as ex:
                status.append({"cat": name, "source": "plugin: " + pname, "ok": False, "error": str(ex)[:150]})
            print(("OK  " if status[-1]["ok"] else "ERR ") + f"[{name}] plugin {pname} -> {status[-1].get('count', status[-1].get('error'))}")
        for url, is_topic, feed_only in sources:
            label = url if not is_topic else "Google News: " + urllib.parse.unquote(url.split("q=")[1].split("&")[0]).replace(" when:2d", "")
            try:
                feed_name, entries = parse_feed(url, is_topic)
                kept = 0
                for e in entries:
                    fetched.add(e["id"])
                    if now - e["ts"] > max_age:
                        continue
                    kw = feed_only or (only if not is_topic else [])
                    hay = " " + re.sub(r"[^a-z0-9 ]", " ", (e["title"] + " " + e["text"]).lower()) + " "
                    if kw and not any(f" {w} " in hay or (len(w) > 5 and w in hay) for w in kw):
                        continue
                    if skip and any(f" {w} " in " " + re.sub(r"[^a-z0-9 ]", " ", e["title"].lower()) + " " for w in skip):
                        continue
                    ex = items.get(e["id"])
                    if ex:
                        if name not in ex["cats"]:
                            ex["cats"].append(name)
                    else:
                        e["cats"] = [name]
                        items[e["id"]] = e
                    kept += 1
                status.append({"cat": name, "source": label, "name": feed_name, "ok": True, "count": kept})
            except Exception as ex:
                status.append({"cat": name, "source": label, "ok": False, "error": str(ex)[:150]})
            print(("OK  " if status[-1]["ok"] else "ERR ") + f"[{name}] {label} -> {status[-1].get('count', status[-1].get('error'))}")

    nl_cfg = cfg_all.get("newsletters")
    if nl_cfg:
        nl_name, nl_items = newsletter_items(nl_cfg, cfg, status, now)
        cat_names.append(nl_name)
        for it in nl_items:
            items[it["id"]] = it

    # keep recent stories from the last run if a feed was down this time
    for pid, p in prev.items():
        if pid not in items and pid not in fetched and not p.get("nl") and now - p["ts"] <= max_age and any(c in cat_names for c in p.get("cats", [])):
            p = dict(p, text=p.get("text", p.get("summary", "")))
            items[pid] = p

    # drop blocked sources / ad-like or junk headlines
    bsrc = [b.lower() for b in cfg.get("block_sources", []) or []]
    bwords = [b.lower() for b in cfg.get("block_words", []) or []]
    def blocked(it):
        src, title = it["source"].lower(), it["title"].lower()
        return any(b in src for b in bsrc) or any(b in title for b in bwords)
    dropped = [i for i in items.values() if blocked(i)]
    for i in dropped:
        items.pop(i["id"], None)

    # de-duplicate the same story told twice (other source or reworded headline)
    uniq = []
    for it in sorted(items.values(), key=lambda x: -x["ts"]):
        w = words(it["title"])
        dup = next((u for u in uniq if similar(w, u["_w"])), None)
        if dup:
            for c in it["cats"]:
                if c not in dup["cats"]:
                    dup["cats"].append(c)
            if len(it.get("text", "")) > len(dup.get("text", "")):  # keep the better summary
                dup["text"] = it["text"]
            continue
        it["_w"] = w
        uniq.append(it)
    for u in uniq:
        u.pop("_w", None)

    # cap per category
    counts, final = {}, []
    for it in uniq:
        it["cats"] = [c for c in it["cats"] if counts.get(c, 0) < per_cat]
        if not it["cats"]:
            continue
        for c in it["cats"]:
            counts[c] = counts.get(c, 0) + 1
        final.append(it)

    cache = {}
    if CACHE.exists():
        try:
            cache = json.loads(CACHE.read_text())
        except Exception:
            pass
    lim = int(cfg["summary_words"]) + 10  # summaries written under older, looser limits get redone
    cache = {k: v for k, v in cache.items() if not (v.get("s") and len(v["s"].split()) > lim)}
    cache = {k: v for k, v in cache.items() if v.get("st") != "no-article-text"
             and not (v.get("st") == "insufficient" and v.get("t", 0) < 1796294400)
             and not ("too-short" in (v.get("st") or "") and v.get("t", 0) < 1796295600)}  # retry after rule changes
    audit = []
    made = enrich(final, cfg, cache, audit)
    stale = [it for it in final if cache.get(it["id"], {}).get("stale")]
    if stale:
        print(f"  Dropped {len(stale)} old stories re-posted with a new date: " +
              "; ".join(f'{i["source"]} ({cache[i["id"]]["stale"]})' for i in stale[:5]))
        final = [it for it in final if not cache.get(it["id"], {}).get("stale")]

    for it in final:
        c = cache.get(it["id"], {})
        if c.get("url") and "news.google.com" in it["link"] and "news.google.com" not in c["url"]:
            it["link"] = c["url"]  # open the real article, not a Google redirect
        if not it.get("img") and c.get("img"):
            it["img"] = c["img"]
        if not it.get("nl"):
            it["summary"] = c.get("s") or shorten(it.get("text", ""), cfg["summary_words"])
            it["ai"] = bool(c.get("s"))
        it.pop("text", None)

    if audit:
        old_audit = []
        if AUDIT.exists():
            try:
                old_audit = json.loads(AUDIT.read_text())
            except Exception:
                pass
        AUDIT.parent.mkdir(exist_ok=True)
        AUDIT.write_text(json.dumps((audit + old_audit)[:60], ensure_ascii=False, indent=0))

    live = {it["id"] for it in final}
    cache = {k: v for k, v in cache.items() if k in live or now - v.get("t", 0) < 3 * 86400}
    CACHE.parent.mkdir(exist_ok=True)
    CACHE.write_text(json.dumps(cache))
    if xstate:
        X_STATE.write_text(json.dumps(xstate))

    OUT.write_text(json.dumps({
        "title": cfg.get("title", "My News"), "generated": now,
        "categories": cat_names, "items": final, "status": status,
    }, ensure_ascii=False, separators=(",", ":")))
    bad = sum(1 for s in status if not s["ok"])
    print(f"\n{len(final)} stories, {len(dropped)} blocked, {made} new AI summaries, {bad}/{len(status)} sources failed")


if __name__ == "__main__":
    main()
