from agent.config import Settings
from agent.eligibility import assess
from agent.validate import check_document
from agent.sender import cv_for
from agent.models import AppStatus, Application, Score, content_key
from agent.drafting import draft_letter
from agent.providers.llm import parse_score
from agent.providers.base import JobSource, LLMProvider, MailProvider


SYSTEM = "Rate 0-100 how well this internship fits the candidate profile. Reply with the integer only."


def run(settings: Settings, sources: list[JobSource], llm: LLMProvider,
        mail: MailProvider, seen: set[str], profile: str = "", enricher=None,
        auto_ok: int = 0, stats: dict | None = None) -> list[Application]:
    """auto_ok = how many auto-approvals are still allowed in this run (0 = none)."""
    apps: list[Application] = []
    st = stats if stats is not None else {}
    for k in ("fetched", "new", "scored", "llm_errors", "rejected", "drafted"):
        st.setdefault(k, 0)
    budget = settings.max_scored_per_run
    for src in sources:
        for job in src.fetch():
            st["fetched"] += 1
            ck = content_key(job.company, job.title, job.location, job.source, job.external_id)
            if job.dedup_key in seen or ck in seen:  # duplicate prevention (same id, or same offer on another board)
                continue
            st["new"] += 1
            if budget <= 0:
                break  # stay within free-tier quotas; remaining jobs are picked up next run
            budget -= 1
            seen.add(job.dedup_key)
            seen.add(ck)
            if enricher:
                job = enricher(job)
            app = Application(job=job)
            el = assess(job.title, job.description, job.location, job.company, profile, job.source)
            app.eligibility, app.pfa_class = el.summary(), el.pfa_class
            if not el.passed:  # hard rule: no LLM call, no draft
                app.score = Score(value=0, reasons=el.reasons)
                app.score_detail = el.summary()
                st["ineligible"] = st.get("ineligible", 0) + 1
                app.move(AppStatus.REJECTED)
                apps.append(app)
                continue
            try:
                app.score = Score(value=parse_score(llm.complete(SYSTEM, f"{profile}\n\nJOB: {job.title} at {job.company} ({job.location})\n{job.description}")))
            except Exception:  # noqa: BLE001 - LLM outage: leave for a later run, do not mark as seen
                seen.discard(job.dedup_key)
                st["llm_errors"] += 1
                break
            st["scored"] += 1
            app.score_detail = f"score LLM: {app.score.value}/100\n{el.summary()}"
            app.move(AppStatus.SCORED)
            if app.score.value < settings.min_score:
                st["rejected"] += 1
                app.move(AppStatus.REJECTED)
                apps.append(app)
                continue
            app.draft = draft_letter(llm, profile, job)
            st["drafted"] += 1
            app.move(AppStatus.DRAFTED)
            chk = check_document(app.draft, job, profile, cv_for(job, settings))
            app.doc_check = chk.summary()
            if not chk.ok:  # stays DRAFTED: visible in the dashboard as "a corriger", can't be approved
                st["doc_blocked"] = st.get("doc_blocked", 0) + 1
                apps.append(app)
                continue
            app.move(AppStatus.PENDING_APPROVAL)
            if (auto_ok > 0 and settings.auto_send_min_score > 0 and job.contact_email
                    and app.score.value >= settings.auto_send_min_score):
                app.move(AppStatus.APPROVED)  # explicit opt-in policy; sending still honors DRY_RUN and caps
                app.auto_approved = True
                auto_ok -= 1
            apps.append(app)
    return apps
