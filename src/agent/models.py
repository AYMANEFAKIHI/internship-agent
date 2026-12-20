from enum import StrEnum
from pydantic import BaseModel, Field


class AppStatus(StrEnum):
    DISCOVERED = "discovered"
    SCORED = "scored"
    REJECTED = "rejected"
    DRAFTED = "drafted"
    PENDING_APPROVAL = "pending_approval"
    APPROVED = "approved"
    SENT = "sent"
    APPLIED = "applied"  # applied by hand on the employer portal
    FAILED = "failed"


# Allowed transitions of the application state machine.
TRANSITIONS: dict[AppStatus, set[AppStatus]] = {
    AppStatus.DISCOVERED: {AppStatus.SCORED, AppStatus.REJECTED},
    AppStatus.SCORED: {AppStatus.DRAFTED, AppStatus.REJECTED},
    AppStatus.DRAFTED: {AppStatus.PENDING_APPROVAL},
    AppStatus.PENDING_APPROVAL: {AppStatus.APPROVED, AppStatus.REJECTED},
    AppStatus.APPROVED: {AppStatus.SENT, AppStatus.FAILED, AppStatus.APPLIED},
    AppStatus.FAILED: {AppStatus.APPROVED},
}


class Job(BaseModel):
    source: str
    external_id: str
    title: str
    company: str
    location: str = ""
    url: str
    description: str = ""
    contact_email: str | None = None

    @property
    def dedup_key(self) -> str:
        return f"{self.source}:{self.external_id}".lower()


import re as _re


def _n(x: str) -> str:
    return _re.sub(r"[^a-z0-9]+", "", (x or "").lower())


def _city(location: str) -> str:
    """Coarse place: first comma-separated part ("Rabat, Maroc" and "Rabat" agree; Paris and Berlin do not)."""
    return _n(_re.split(r"[,/|(]", location or "")[0])


def content_key(company: str, title: str, location: str = "", source: str = "", external_id: str = "") -> str:
    """Identity of a vacancy across boards: employer + title + coarse location.

    - Known employer: same company/title/city published on two boards -> same key (cross-board dedup). The same
      title in another city is a different vacancy; a legitimate repost keeps its own source id and is caught by
      dedup_key first, so only a repost under a NEW id with the same employer/title/city is merged (intended).
    - Unknown employer (alert-mail sources): the title alone proves nothing, so the key is the source id. Distinct
      vacancies with the same title are never merged."""
    if not _n(company):
        return f"u:{_n(source)}:{_n(external_id)}" if (source or external_id) else f"t:{_n(title)}:{_city(location)}"
    return f"c:{_n(company)}:{_n(title)}:{_city(location)}"


class Score(BaseModel):
    value: int = Field(ge=0, le=100)
    reasons: list[str] = []


class Application(BaseModel):
    job: Job
    status: AppStatus = AppStatus.DISCOVERED
    score: Score | None = None
    draft: str = ""
    auto_approved: bool = False
    eligibility: str = ""
    pfa_class: str = ""
    score_detail: str = ""
    doc_check: str = ""

    def move(self, new: AppStatus) -> None:
        if new not in TRANSITIONS.get(self.status, set()):
            raise ValueError(f"illegal transition {self.status} -> {new}")
        self.status = new
