import re

import httpx
from agent.models import Job


def _match(title: str, keywords: list[str]) -> bool:
    return not keywords or any(re.search(rf"\b{re.escape(k)}s?\b", title, re.I) for k in keywords)


class _Counted:
    attempts = 0
    errors = 0

    def _get(self, url, **kw):
        """GET with accounting: network errors and 429/5xx count as errors; 404 (unknown board) does not."""
        self.attempts += 1
        try:
            r = self.client.get(url, **kw)
        except httpx.HTTPError:
            self.errors += 1
            return None
        if r.status_code == 429 or r.status_code >= 500:
            self.errors += 1
            return None
        return r if r.status_code == 200 else None


class GreenhouseSource(_Counted):
    name = "greenhouse"
    def __init__(self, boards, keywords, client=None):
        self.boards, self.keywords = boards, keywords
        self.client = client or httpx.Client(timeout=20)
    def fetch(self) -> list[Job]:
        out = []
        for b in self.boards:
            r = self._get(f"https://boards-api.greenhouse.io/v1/boards/{b}/jobs", params={"content": "true"})
            if r is None:
                continue  # one flaky source must not stop the run
            for j in r.json().get("jobs", []):
                if _match(j["title"], self.keywords):
                    out.append(Job(source=f"greenhouse:{b}", external_id=str(j["id"]), title=j["title"], company=b,
                                   location=(j.get("location") or {}).get("name", ""), url=j["absolute_url"],
                                   description=j.get("content", "")[:4000]))
        return out


class LeverSource(_Counted):
    name = "lever"
    def __init__(self, companies, keywords, client=None):
        self.companies, self.keywords = companies, keywords
        self.client = client or httpx.Client(timeout=20)
    def fetch(self) -> list[Job]:
        out = []
        for c in self.companies:
            r = self._get(f"https://api.lever.co/v0/postings/{c}", params={"mode": "json"})
            if r is None:
                continue  # one flaky source must not stop the run
            for j in r.json():
                if _match(j["text"], self.keywords):
                    out.append(Job(source=f"lever:{c}", external_id=j["id"], title=j["text"], company=c,
                                   location=(j.get("categories") or {}).get("location", ""), url=j["hostedUrl"],
                                   description=(j.get("descriptionPlain") or "")[:4000]))
        return out


class RemotiveSource(_Counted):
    """Remotive terms: max ~4 fetches/day, attribution required, jobs delayed 24h."""
    name = "remotive"
    def __init__(self, searches, keywords, client=None):
        self.searches, self.keywords = searches, keywords
        self.client = client or httpx.Client(timeout=20)
    def fetch(self) -> list[Job]:
        out = []
        for s in self.searches:
            r = self._get("https://remotive.com/api/remote-jobs", params={"search": s})
            if r is None:
                continue  # one flaky source must not stop the run
            for j in r.json().get("jobs", []):
                if _match(j["title"], self.keywords):
                    out.append(Job(source="remotive", external_id=str(j["id"]), title=j["title"],
                                   company=j["company_name"], location=j.get("candidate_required_location", ""),
                                   url=j["url"], description=j.get("description", "")[:4000]))
        return out
