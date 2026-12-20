"""Job-board alert emails (Rekrute, Emploi.ma) read over IMAP: no scraping, only the user's own alerts."""
import datetime
import email
import imaplib
import re
from html.parser import HTMLParser

from agent.models import Job

SENDERS = {"rekrute": "rekrute.email", "emploi.ma": "emploi.ma"}
PATTERNS = {
    "rekrute": re.compile(r"rekrute\.com/(\d+)-emploi\.html"),
    "emploi.ma": re.compile(r"emploi\.ma/offre-emploi-maroc/[^?#\s]*?-(\d+)(?:[?#]|$)"),
}


class _Anchors(HTMLParser):
    def __init__(self):
        super().__init__()
        self.items: list[tuple[str, str]] = []
        self._href: str | None = None
        self._text = ""

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self._href, self._text = dict(attrs).get("href", ""), ""

    def handle_data(self, data):
        if self._href is not None:
            self._text += data

    def handle_endtag(self, tag):
        if tag == "a" and self._href is not None:
            self.items.append((self._href, " ".join(self._text.split())))
            self._href = None


def parse_alert(board: str, html: str) -> list[Job]:
    p = _Anchors()
    p.feed(html)
    pat, jobs = PATTERNS[board], {}
    for href, text in p.items:
        m = pat.search(href)
        if not m or len(text) < 8 or text.lower() in {"voir l´offre", "voir l'offre", "lancer 4k"}:
            continue
        jid = m.group(1)
        if jid not in jobs:
            jobs[jid] = Job(source=board, external_id=jid, title=text[:200], company="", location="Maroc",
                            url=href.split("?")[0])
    return list(jobs.values())


class MailAlertSource:
    name = "mail_alerts"

    def __init__(self, address: str, app_password: str, days: int = 3):
        self.address, self.pw, self.days = address, app_password.replace(" ", ""), days

    def fetch(self) -> list[Job]:
        out: list[Job] = []
        try:
            m = imaplib.IMAP4_SSL("imap.gmail.com")
            m.login(self.address, self.pw)
            m.select("INBOX", readonly=True)
            since = (datetime.date.today() - datetime.timedelta(days=self.days)).strftime("%d-%b-%Y")
            for board, sender in SENDERS.items():
                _, ids = m.search(None, f'(SINCE {since} FROM "{sender}")')
                for i in ids[0].split():
                    _, data = m.fetch(i, "(BODY.PEEK[])")
                    msg = email.message_from_bytes(data[0][1])
                    for part in msg.walk():
                        if part.get_content_type() == "text/html":
                            html = part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8", "ignore")
                            out += parse_alert(board, html)
            m.logout()
        except (imaplib.IMAP4.error, OSError):
            return out  # mailbox unreachable: skip this source, keep the run alive
        return out
