from agent.config import Settings
from agent.models import AppStatus, Application, Score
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
            if job.dedup_key in seen:  # duplicate prevention
                continue
            st["new"] += 1
            if budget <= 0:
                break  # stay within free-tier quotas; remaining jobs are picked up next run
            budget -= 1
            seen.add(job.dedup_key)
            if enricher:
                job = enricher(job)
            app = Application(job=job)
            try:
                app.score = Score(value=parse_score(llm.complete(SYSTEM, f"{profile}\n\nJOB: {job.title} at {job.company} ({job.location})\n{job.description}")))
            except Exception:  # noqa: BLE001 - LLM outage: leave for a later run, do not mark as seen
                seen.discard(job.dedup_key)
                st["llm_errors"] += 1
                break
            st["scored"] += 1
            app.move(AppStatus.SCORED)
            if app.score.value < settings.min_score:
                st["rejected"] += 1
                app.move(AppStatus.REJECTED)
                apps.append(app)
                continue
            app.draft = draft_letter(llm, profile, job)
            st["drafted"] += 1
            app.move(AppStatus.DRAFTED)
            app.move(AppStatus.PENDING_APPROVAL)
            if (auto_ok > 0 and settings.auto_send_min_score > 0 and job.contact_email
                    and app.score.value >= settings.auto_send_min_score):
                app.move(AppStatus.APPROVED)  # explicit opt-in policy; sending still honors DRY_RUN and caps
                app.auto_approved = True
                auto_ok -= 1
            apps.append(app)
    return apps
