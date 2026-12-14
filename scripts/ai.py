"""Careful AI summaries: grounded in the article text, with automatic fact checks.

Auth: uses ANTHROPIC_API_KEY if set, otherwise Workload Identity Federation
(ANTHROPIC_FEDERATION_RULE_ID etc. + ANTHROPIC_IDENTITY_TOKEN_FILE), both handled by the SDK.
"""
import json, os, re, sys, time

_client = None


for _k in [k for k, v in os.environ.items() if k.startswith("ANTHROPIC_") and not v.strip()]:
    del os.environ[_k]  # GitHub passes unset secrets/variables as empty strings


def available():
    return bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_IDENTITY_TOKEN_FILE"))


import threading
_lock = threading.Lock()


def client():
    global _client
    with _lock:  # one client = one sign-in (a GitHub token can only be exchanged once)
        if _client is None:
            import anthropic
            _client = anthropic.Anthropic(max_retries=3, timeout=60)
    return _client


def warm_up(model):
    """Sign in once, before any parallel work. Free call (token counting). Returns error text or ''."""
    try:
        client().messages.count_tokens(model=model, messages=[{"role": "user", "content": "hi"}])
        return ""
    except Exception as ex:
        return f"{type(ex).__name__}: {str(ex)[:200]}"


DEBUG = []
_thinking_ok = [True]


LAST_STOP = [""]


def ask(model, prompt, max_tokens=400):
    kw = dict(model=model, max_tokens=max_tokens + 400, messages=[{"role": "user", "content": prompt}])
    r = None
    if _thinking_ok[0]:
        try:  # summaries don't need extended thinking; keep the whole budget for the answer
            r = client().messages.create(thinking={"type": "disabled"}, **kw)
        except Exception as ex:
            if "thinking" in str(ex).lower() and "400" in str(ex) or "invalid_request" in str(ex):
                _thinking_ok[0] = False
            else:
                raise
    if r is None:
        r = client().messages.create(**kw)
    text = "".join(b.text for b in r.content if getattr(b, "type", "") == "text").strip()
    LAST_STOP[0] = f"{r.stop_reason}, {getattr(r.usage, 'output_tokens', '?')} tokens out"
    if not text and len(DEBUG) < 3:
        DEBUG.append(f"empty reply: stop_reason={r.stop_reason}, blocks={[getattr(b, 'type', '?') for b in r.content]}")
    return text


# ---------- fact check: every number in the summary must appear in the source ----------
_NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")


def nums(text):
    out = set()
    for m in _NUM.findall(text or ""):
        n = m.replace(",", "").rstrip(".")
        if n:
            out.add(n.lstrip("0") or "0")
    return out


def unsupported_numbers(summary, *sources):
    have = set()
    for s in sources:
        have |= nums(s)
    return sorted(n for n in nums(summary) if n not in have)


def trim_to_sentence(text, max_words):
    """Keep whole sentences only, up to max_words. Never cuts mid-sentence; returns '' if impossible."""
    out = []
    for sent in re.split(r"(?<=[.!?])\s+", text.strip()):
        if len((" ".join(out + [sent])).split()) > max_words:
            break
        out.append(sent)
    return " ".join(out) if out and len(" ".join(out).split()) >= 15 else ""


# ---------- article summaries ----------
ARTICLE_PROMPT = """You write short summaries for a personal news app. Summarise the news article below.

Rules — follow all of them:
- ONE paragraph of at most {words} words (aim for {words} - 10 to {words}), plain clear English, ending with a full stop.
- Use ONLY facts stated in the article text. Do not add background, context, predictions or opinions,
  and do not add details you may know from elsewhere (reasons, injuries, venues, titles, who said what).
- If the article reports a claim by a person or party, say who made it ("the petitioner said", "the opposition alleged").
- Copy names, numbers, amounts, dates and places exactly as written. Do not convert units or round.
- Keep attributions ("police said", "according to the company") and qualifiers ("alleged", "proposed", "reportedly"). Never turn a claim or allegation into a fact.
- For court stories, say which court and what it actually decided or ordered (or that it only heard/reserved/issued notice).
- Lead with the most important new fact. No headline, no preamble, no bullet points.
- If the text is not really the article (paywall, cookie notice, login page, unrelated page) or is too thin to summarise, reply with exactly: INSUFFICIENT

Headline: {title}
Source: {source}

Article text:
\"\"\"{text}\"\"\""""


def summarize_article(model, title, source, text, words=60):
    """Returns (summary or None, status)."""
    prompt = ARTICLE_PROMPT.format(words=words, title=title, source=source, text=text)
    for attempt in (1, 2):
        out = ask(model, prompt, max_tokens=300)
        if not out or out.strip().upper().startswith("INSUFFICIENT"):
            return None, "insufficient"
        out = re.sub(r"\s+", " ", out).strip()
        bad = unsupported_numbers(out, text, title)
        limit = words + 10
        if not bad and len(out.split()) > limit and attempt == 2:
            out = trim_to_sentence(out, limit)  # still too long: keep only whole sentences
        if not bad and out and len(out.split()) <= limit:
            return out, "ok"
        prompt += (f"\n\nYour previous attempt used numbers not in the article ({', '.join(bad)}) "
                   "or was too long. Try again, strictly following the rules." if bad else
                   f"\n\nYour previous attempt was too long. Keep it under {words} words.")
    return None, "failed-check"


# ---------- newsletter → separate stories ----------
NEWSLETTER_PROMPT = """Below is a news newsletter email. Extract the separate news stories it covers, for a personal news app.

Rules:
- Skip ads, sponsored sections, promotions, event/subscription/podcast plugs, job posts, "read in browser"/unsubscribe text and the editor's greeting.
- For each real story give: a short factual headline, a summary of up to {words} words, and the link label of its "read more" link, copied EXACTLY from the [text](L1) style links in the email, e.g. "L3" (or "" if none).
- Use ONLY facts written in the email. Copy names and numbers exactly. Keep attributions and qualifiers ("alleged", "proposed"). No opinions or outside knowledge.
- At most 12 stories. If there are no real news stories, return [].
- Reply with ONLY a JSON array: [{{"headline": "...", "summary": "...", "url": "L3"}}]

Newsletter from: {sender}
Subject: {subject}

Email:
\"\"\"{text}\"\"\""""


def split_newsletter(model, sender, subject, text, links, words=60):
    # Newsletter links are long tracking URLs; copying them used up the AI's reply. Swap in short labels (L1, L2...)
    # for the AI, then map its answer back. This also means the AI can only pick links that are really in the email.
    labels, short = {}, text
    for url in sorted(set(links), key=len, reverse=True):
        lab = labels.setdefault(url, f"L{len(labels) + 1}")
        short = short.replace(f"]({url})", f"]({lab})")
    back = {v: k for k, v in labels.items()}
    out = ask(model, NEWSLETTER_PROMPT.format(words=words, sender=sender, subject=subject, text=short), max_tokens=3000)
    m = re.search(r"\[.*\]", out or "", re.S)
    try:
        stories = json.loads(m.group(0)) if m else []
    except Exception:
        print(f"  newsletter '{subject[:60]}': AI reply was not readable JSON: {(out or '')[:200]!r}", file=sys.stderr)
        return []
    good, no_text, bad_num = [], 0, 0
    for s in stories:
        h, summ, url = (s.get("headline") or "").strip(), (s.get("summary") or "").strip(), (s.get("url") or "").strip()
        if not h or not summ:
            no_text += 1
            continue
        if unsupported_numbers(summ + " " + h, text):
            bad_num += 1
            continue  # drop rather than show a possibly wrong number
        url = back.get(url, url if url in links else "")  # label -> real link; never invent links
        good.append({"headline": h, "summary": summ, "url": url})
    # diagnostics (headlines/counts only) so empty newsletters can be explained from the run log
    print(f"  newsletter '{subject[:60]}': {len(text.split())} words in email, AI found {len(stories)}, "
          f"kept {len(good)} (dropped: {bad_num} number check, {no_text} empty)"
          + ("" if m else f"; reply {len(out or '')} chars ({LAST_STOP[0]}), ends: {(out or '')[-120:]!r}"), file=sys.stderr)
    return good
