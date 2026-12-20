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


def content_key(company: str, title: str) -> str:
    """Same offer published on two boards -> same key (company + normalized title)."""
    n = lambda x: _re.sub(r"[^a-z0-9]+", "", x.lower())  # noqa: E731
    return f"c:{n(company)}:{n(title)}"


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
