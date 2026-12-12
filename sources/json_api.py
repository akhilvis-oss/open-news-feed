"""Generic plugin for any JSON news API (many paid providers work this way).

config.yaml:
  plugins:
    - plugin: json_api
      url: "https://api.example.com/v1/news?topic=markets"
      key_env: EXAMPLE_API_KEY          # name of the secret holding your key (optional)
      key_header: "Authorization"       # header to send it in; value becomes "Bearer <key>" if key_prefix is set
      key_prefix: "Bearer "
      items: "data.articles"            # where the list of stories is in the response (dot path)
      fields: {title: "headline", link: "url", time: "published_at", text: "summary", img: "image", source: "publisher"}
      source_name: "Example Wire"       # used when a story has no source field

time can be unix seconds or an ISO date. Only the API's own published fields are used.
"""
import json, os, urllib.request
from datetime import datetime


def _get(obj, path):
    for part in [p for p in (path or "").split(".") if p]:
        obj = obj.get(part) if isinstance(obj, dict) else (obj[int(part)] if isinstance(obj, list) and part.isdigit() else None)
        if obj is None:
            return None
    return obj


def _ts(v):
    if v in (None, ""):
        return None
    if isinstance(v, (int, float)) or str(v).isdigit():
        v = float(v)
        return v / 1000 if v > 1e12 else v
    return datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp()


def fetch(opts):
    headers = {"User-Agent": "open-news-feed", "Accept": "application/json"}
    if opts.get("key_env"):
        key = os.environ.get(opts["key_env"])
        if not key:
            raise RuntimeError(f"{opts['key_env']} secret not set")
        headers[opts.get("key_header", "Authorization")] = opts.get("key_prefix", "") + key
    with urllib.request.urlopen(urllib.request.Request(opts["url"], headers=headers), timeout=20) as r:
        data = json.load(r)
    f = {"title": "title", "link": "url", "time": "published", "text": "summary", "img": "image", "source": "source"}
    f.update(opts.get("fields") or {})
    out = []
    for a in _get(data, opts.get("items", "")) or []:
        out.append({"title": _get(a, f["title"]), "link": _get(a, f["link"]), "ts": _ts(_get(a, f["time"])),
                    "text": _get(a, f["text"]) or "", "img": _get(a, f["img"]) or "",
                    "source": _get(a, f["source"]) or opts.get("source_name", "")})
    return out
