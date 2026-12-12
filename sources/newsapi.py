"""Example plugin: NewsAPI.org (free developer plan, or paid).

config.yaml:
  plugins:
    - plugin: newsapi
      q: "artificial intelligence"     # or: sources: "bbc-news,the-verge" / country: "in"
      page_size: 30

Secret: add NEWSAPI_KEY in GitHub -> Settings -> Secrets and variables -> Actions,
and list it in .github/workflows/update.yml under "Your plugin keys".
Check NewsAPI's terms for what your plan allows.
"""
import json, os, urllib.parse, urllib.request
from datetime import datetime


def fetch(opts):
    key = os.environ.get("NEWSAPI_KEY")
    if not key:
        raise RuntimeError("NEWSAPI_KEY secret not set")
    params = {k: opts[k] for k in ("q", "sources", "country", "category", "language") if opts.get(k)}
    params["pageSize"] = int(opts.get("page_size", 30))
    endpoint = "everything" if params.get("q") and not params.get("country") else "top-headlines"
    req = urllib.request.Request(f"https://newsapi.org/v2/{endpoint}?" + urllib.parse.urlencode(params),
                                 headers={"X-Api-Key": key, "User-Agent": "open-news-feed"})
    with urllib.request.urlopen(req, timeout=20) as r:
        data = json.load(r)
    out = []
    for a in data.get("articles", []):
        ts = datetime.fromisoformat(a["publishedAt"].replace("Z", "+00:00")).timestamp() if a.get("publishedAt") else None
        out.append({"title": a.get("title"), "link": a.get("url"), "ts": ts,
                    "text": a.get("description") or "", "img": a.get("urlToImage") or "",
                    "source": (a.get("source") or {}).get("name") or "NewsAPI"})
    return out
