"""Fetch a job page to get its text and any application email. Called only for new jobs."""
import re

import httpx

from agent.models import Job

EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
IGNORE_LOCAL = ("noreply", "no-reply", "donotreply", "unsubscribe", "privacy", "support", "contact@rekrute", "info@rekrute")
IGNORE_DOMAIN = ("rekrute.com", "rekrute.email", "emploi.ma", "sentry.io", "example.com", "wixpress.com")


def page_text(html: str) -> str:
    html = re.sub(r"(?is)<(script|style|noscript).*?</\1>", " ", html)
    return " ".join(re.sub(r"(?s)<[^>]+>", " ", html).split())


def find_email(text: str) -> str | None:
    for m in EMAIL.findall(text):
        local, _, domain = m.lower().partition("@")
        if domain.endswith(IGNORE_DOMAIN) or any(local.startswith(x) for x in IGNORE_LOCAL):
            continue
        if domain.split(".")[-1] in {"png", "jpg", "gif", "svg", "webp"}:
            continue
        return m
    return None


def enrich(job: Job, client: httpx.Client | None = None) -> Job:
    """Mail-alert jobs only carry a title: add the page text and a contact email when present."""
    if job.description or job.source not in {"rekrute", "emploi.ma"}:
        return job
    try:
        r = (client or httpx.Client(timeout=15, follow_redirects=True,
                                    headers={"User-Agent": "internship-agent (personal use)"})).get(job.url)
        if r.status_code != 200:
            return job
    except httpx.HTTPError:
        return job
    text = page_text(r.text)
    return job.model_copy(update={"description": text[:4000], "contact_email": job.contact_email or find_email(text)})
