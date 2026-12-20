from pathlib import Path

from agent.config import Settings
from agent.models import AppStatus
from agent.store import Store
from agent.validate import check_document


def load_profile() -> str:
    p = Path("config/profile.md")
    return p.read_text() if p.exists() else ""


def cv_for(job, settings: Settings) -> list[str]:
    """French CV for Moroccan/French-language sources, English CV otherwise; none if the file is missing."""
    french = job.source in {"contacts", "rekrute", "emploi.ma"}
    path = settings.cv_fr_path if french else settings.cv_en_path
    return [path] if Path(path).is_file() else []


def send_approved(store: Store, settings: Settings, mail) -> list[str]:
    """Idempotent: only APPROVED applications are touched, and SENT is recorded right after a
    confirmed send, so a retry can never email the same job twice."""
    out: list[str] = []
    budget = settings.max_applications_per_day - store.count_today("sent")
    for a in store.by_status(AppStatus.APPROVED):
        key = a.job.dedup_key
        if not a.job.contact_email:
            out.append(f"manual apply needed (no email): {a.job.url}")
            continue
        chk = check_document(a.draft, a.job, load_profile(), cv_for(a.job, settings))
        if not chk.ok:  # defense in depth: validation runs again right before any send
            store.log(key, "send_blocked", chk.summary())
            out.append(f"blocked by document validation: {key}")
            continue
        if budget <= 0:
            out.append("daily cap reached; remaining approvals wait for tomorrow")
            break
        if settings.dry_run:
            store.log(key, "dry_run_send", a.job.contact_email)
            out.append(f"[dry-run] would send to {a.job.contact_email}: {a.job.title}")
            continue
        try:
            mail.send(a.job.contact_email, f"Candidature - {a.job.title}", a.draft, cv_for(a.job, settings))
        except Exception as e:  # noqa: BLE001
            a.move(AppStatus.FAILED)
            store.save(a)
            store.log(key, "send_failed", type(e).__name__)
            out.append(f"failed: {key}")
            continue
        a.move(AppStatus.SENT)
        store.save(a)
        store.log(key, "sent", a.job.contact_email)
        budget -= 1
        out.append(f"sent: {key}")
    return out
