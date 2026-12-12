"""Get the readable text of a news article (and the real URL behind Google News links)."""
import re, urllib.request

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")


DECODE_ERRORS = []


def real_url(url):
    """Google News RSS links hide the publisher URL; decode it. Returns url unchanged on failure."""
    if "news.google.com" not in url:
        return url
    try:
        from googlenewsdecoder import gnewsdecoder
        r = gnewsdecoder(url, interval=0, timeout=10)
        if (r.get("status") or r.get("success")) and r.get("decoded_url"):
            return r["decoded_url"]
        DECODE_ERRORS.append(str(r.get("message") or r)[:160])
    except Exception as ex:
        DECODE_ERRORS.append(f"{type(ex).__name__}: {str(ex)[:140]}")
    return url


def fetch_html(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "en;q=0.9",
                                               "Accept": "text/html,application/xhtml+xml"})
    with urllib.request.urlopen(req, timeout=15) as r:
        if "html" not in (r.headers.get("Content-Type") or "html"):
            return ""
        raw = r.read(3_000_000)
        cs = r.headers.get_content_charset() or "utf-8"
    return raw.decode(cs, errors="replace")


def _keywords(t):
    return {w for w in re.sub(r"[^a-z0-9 ]", " ", t.lower()).split() if len(w) > 3}


LAST_REASON = {}


PAGE_DATE = {}  # feed link -> publish date found on the article page


def article_text(url, title, max_words=1200):
    """Returns (text, final_url, image) — text is '' if unreadable or clearly not this story.
    The reason for an empty result is kept in LAST_REASON[url]."""
    final, img = real_url(url), ""
    if "news.google.com" in final:
        LAST_REASON[url] = "google-link-not-decoded"
        return "", final, img
    try:
        import trafilatura
        html = fetch_html(final)
        text = trafilatura.extract(html, include_comments=False, include_tables=False,
                                   favor_precision=True, url=final) or ""
        try:
            meta = trafilatura.extract_metadata(html)
            img = (meta.image or "") if meta else ""
            if meta and meta.date:
                PAGE_DATE[url] = str(meta.date)[:10]  # the article's own publish date, e.g. 2026-08-14
        except Exception:
            pass
    except Exception as ex:
        LAST_REASON[url] = "fetch-" + (str(getattr(ex, "code", "")) or type(ex).__name__)
        return "", final, img
    words = text.split()
    if len(words) < 40:
        LAST_REASON[url] = f"too-short({len(words)}w)"
        return "", final, img  # paywall teaser, cookie wall, blocked page…
    # sanity check: the page should be about the headline
    kw = _keywords(title)
    if kw and len(kw & _keywords(" ".join(words[:600]))) / len(kw) < 0.4:
        LAST_REASON[url] = "not-matching-headline"
        return "", final, img
    return " ".join(words[:max_words]), final, img
