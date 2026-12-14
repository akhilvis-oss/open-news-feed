"""Read newsletters from a Gmail label (read-only) and turn them into plain text with links."""
import email, email.policy, hashlib, html, imaplib, re, time
from email.utils import parseaddr, parsedate_to_datetime
from html.parser import HTMLParser


class _ToText(HTMLParser):
    """HTML email -> text, keeping links as [text](url)."""
    BLOCK = {"p", "div", "br", "tr", "li", "h1", "h2", "h3", "h4", "h5", "h6", "table", "section", "article"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.links, self.skip, self.href, self.atext = [], set(), 0, None, []

    def handle_starttag(self, tag, attrs):
        if tag in ("style", "script", "head", "title"):
            self.skip += 1
        elif tag == "a":
            self.href = dict(attrs).get("href")
            self.atext = []
        elif tag in self.BLOCK:
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in ("style", "script", "head", "title"):
            self.skip = max(0, self.skip - 1)
        elif tag == "a":
            t = " ".join("".join(self.atext).split())
            h = self.href or ""
            if h.startswith("http") and t:
                self.out.append(f"[{t}]({h})")
                self.links.add(h)
            else:
                self.out.append(t)
            self.href = None
        elif tag in self.BLOCK:
            self.out.append("\n")

    def handle_data(self, data):
        if self.skip:
            return
        (self.atext if self.href is not None else self.out).append(data)


def to_text(html_body):
    p = _ToText()
    p.feed(html_body)
    text = "".join(p.out)
    text = re.sub(r"[ \t\xa0‌​]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text).strip()
    return text, p.links


def fetch(user, app_password, label="Newsletters", since_days=2, max_words=5000):
    """Yield dicts: msgid, sender, subject, ts, text, links. Mailbox is opened READ-ONLY."""
    M = imaplib.IMAP4_SSL("imap.gmail.com")
    M.login(user, app_password)
    try:
        typ, _ = M.select(f'"{label}"', readonly=True)
        if typ != "OK":
            raise RuntimeError(f'Gmail label "{label}" not found')
        since = time.strftime("%d-%b-%Y", time.gmtime(time.time() - since_days * 86400))
        typ, data = M.search(None, "SINCE", since)
        for num in (data[0].split() if data and data[0] else [])[-40:]:
            typ, msg = M.fetch(num, "(BODY.PEEK[])")  # PEEK: don't mark as read
            if typ != "OK" or not msg or not isinstance(msg[0], tuple):
                continue
            m = email.message_from_bytes(msg[0][1], policy=email.policy.default)
            name, addr = parseaddr(str(m.get("From", "")))
            msgid = str(m.get("Message-ID", "")) or hashlib.sha1(msg[0][1][:2000]).hexdigest()
            try:
                ts = int(parsedate_to_datetime(str(m.get("Date"))).timestamp())
            except Exception:
                ts = int(time.time())
            part = m.get_body(preferencelist=("html", "plain"))
            if part is None:
                continue
            body = part.get_content()
            if part.get_content_type() == "text/html":
                text, links = to_text(body)
            else:
                text = body
                links = set(re.findall(r"https?://\S+", body))
                text = re.sub(r"(https?://\S+)", r"[link](\1)", text)
            sender, subject = (name or addr).strip().strip('"'), str(m.get("Subject", ""))
            if re.match(r"(?i)\s*(fwd?|fw)\s*:", subject):  # forwarded by hand: show the original newsletter, not you
                subject = re.sub(r"(?i)^\s*((fwd?|fw)\s*:\s*)+", "", subject)
                orig = re.search(r"From:\s*\**\s*([^<\n*]+?)\s*\**\s*<", text)
                if orig:
                    sender = orig.group(1).strip().strip('"')
            yield {"msgid": msgid, "sender": sender, "subject": subject,
                   "ts": ts, "text": " ".join(text.split(" ")[:max_words]), "links": links, "addr": addr}
    finally:
        try:
            M.logout()
        except Exception:
            pass
