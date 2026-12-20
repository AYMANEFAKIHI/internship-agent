import json
from pathlib import Path
import typer
from agent.models import AppStatus, Application
from agent.config import get_settings
from agent.enrich import enrich
from agent.pipeline import run
from agent.providers.llm import FallbackLLM, GeminiLLM, GroqLLM
from agent.providers.mock import MockJobSource, MockLLM, MockMail
from agent.providers.mail_alerts import MailAlertSource
from agent.providers.sources import GreenhouseSource, LeverSource, RemotiveSource
from agent.store import Store

app = typer.Typer()


def guard_mock(s) -> None:
    """The mock LLM and mock job source may only touch a throwaway database (none, or sqlite).
    With a real DATABASE_URL (Supabase/Postgres) they would write fake offers and "75" letters into production."""
    url = (s.database_url or "").strip()
    if s.llm_provider == "mock" and url and not url.startswith("sqlite"):
        typer.echo("REFUSED: LLM_PROVIDER=mock with a non-sqlite DATABASE_URL would write mock data into the real database. "
                   "Set LLM_PROVIDER=gemini (and the keys), or unset DATABASE_URL for a local test.", err=True)
        raise typer.Exit(2)


def build(s):
    guard_mock(s)
    if s.llm_provider == "mock":
        return [MockJobSource()], MockLLM()
    cfg = json.loads(Path("config/sources.json").read_text())
    kw = cfg["keywords"]
    sources = [GreenhouseSource(cfg["greenhouse"], kw), LeverSource(cfg["lever"], kw),
               RemotiveSource(cfg["remotive_search"], kw)]
    if s.gmail_address and s.gmail_app_password:
        sources.append(MailAlertSource(s.gmail_address, s.gmail_app_password))
    llms = []
    if s.gemini_api_key:
        llms.append(GeminiLLM(s.gemini_api_key))
    if s.groq_api_key:
        llms.append(GroqLLM(s.groq_api_key))
    return sources, FallbackLLM(*llms)


@app.command()
def daily() -> None:
    s = get_settings()
    guard_mock(s)  # before the store is even opened
    store = Store(s.database_url or "sqlite:///agent.db")
    sources, llm = build(s)
    profile = Path("config/profile.md").read_text() if Path("config/profile.md").exists() else ""
    auto_ok = 0
    if s.auto_send_min_score > 0:
        handled = store.count_status(AppStatus.SENT, AppStatus.APPLIED)
        if handled >= s.auto_send_after_manual:
            auto_ok = max(0, s.auto_send_max_per_day - store.count_today("auto_approved"))
        else:
            typer.echo(f"auto-send locked: {handled}/{s.auto_send_after_manual} human-handled applications so far")
    from agent import health
    stats: dict = {}
    run_id = store.start_run()
    try:
        new = run(s, sources, llm, MockMail(), store.seen_keys() | store.content_keys(), profile, enrich, auto_ok, stats)
        for a in new:
            store.save(a)
            store.log(a.job.dedup_key, "llm_call", f"score={a.score.value}")
            store.log(a.job.dedup_key, a.status.value, a.job.url)
            if a.auto_approved:
                store.log(a.job.dedup_key, "auto_approved", f"score={a.score.value}")
    except Exception as e:  # noqa: BLE001 - never leave a run marked as running/ok
        from agent.errors import safe_error
        store.finish_run(run_id, health.FAILED, stats, safe_error(e))
        typer.echo(f"RUN FAILED: {safe_error(e)}", err=True)
        raise typer.Exit(1)
    stats.update(health.source_stats(sources))
    status, reason = health.evaluate(stats)
    store.finish_run(run_id, status, stats, reason)
    typer.echo(f"dry_run={s.dry_run} status={status} stats={stats} {reason}")
    if status == health.FAILED:
        raise typer.Exit(1)  # the GitHub job turns red


@app.command()
def health_check(max_age_hours: int = 30) -> None:
    """Exit 1 unless the last run finished OK recently. Wire this to monitoring."""
    from datetime import UTC, datetime, timedelta
    runs_ = _store(get_settings()).last_runs(1)
    if not runs_:
        typer.echo("no run recorded", err=True); raise typer.Exit(1)
    r = runs_[0]
    fin = r["finished"]
    if fin is not None and fin.tzinfo is None:
        fin = fin.replace(tzinfo=UTC)
    if r["status"] != "ok" or fin is None or datetime.now(UTC) - fin > timedelta(hours=max_age_hours):
        typer.echo(f"UNHEALTHY: last run status={r['status']} finished={fin} {r['error'] or ''}", err=True)
        raise typer.Exit(1)
    typer.echo(f"healthy: last run {fin:%Y-%m-%d %H:%M} UTC")


@app.command()
def migrate() -> None:
    """Apply explicit schema migrations (and report what was really applied). Exit 1 on any failure."""
    from agent.errors import safe_error
    s = get_settings()
    try:
        st = Store(s.database_url or "sqlite:///agent.db", auto_migrate=False)
        done = st.migrate()
    except Exception as e:  # noqa: BLE001
        typer.echo(f"MIGRATION FAILED: {safe_error(e)}", err=True)
        raise typer.Exit(1)
    typer.echo(f"applied: {done or 'nothing (already up to date)'}")


@app.command()
def pending() -> None:
    s = get_settings()
    for a in Store(s.database_url or "sqlite:///agent.db").pending():
        typer.echo(f"{a.score.value:3d}  {a.job.company} - {a.job.title}  {a.job.url}")


def _real_llm(s):
    """Never draft real letters with the mock LLM (it once produced the draft '75')."""
    if s.llm_provider == "mock":
        typer.echo("LLM_PROVIDER=mock: refusing to draft real letters. Set LLM_PROVIDER=gemini (and the keys).", err=True)
        raise typer.Exit(1)


def _store(s):
    return Store(s.database_url or "sqlite:///agent.db")


@app.command()
def add(title: str, company: str, url: str, email: str = typer.Option("", help="application email"),
        description: str = typer.Option("", help="offer text, improves the letter")) -> None:
    """Manually add an offer you found (e.g. one that lists an application email) and draft its letter."""
    import hashlib
    from agent.drafting import draft_letter
    from agent.models import Job, Score
    s = get_settings()
    _real_llm(s)
    _, llm = build(s)
    job = Job(source="manual", external_id=hashlib.sha1(url.encode()).hexdigest()[:10], title=title, company=company,
              url=url, description=description, contact_email=email or None)
    st = _store(s)
    if job.dedup_key in st.seen_keys():
        raise typer.Exit("already added")
    profile = Path("config/profile.md").read_text() if Path("config/profile.md").exists() else ""
    a = Application(job=job, score=Score(value=100, reasons=["added manually"]))
    a.draft = draft_letter(llm, profile, job)
    from agent.sender import cv_for
    from agent.validate import check_document
    chk = check_document(a.draft, job, profile, cv_for(job, s))
    a.doc_check = chk.summary()
    for status in (AppStatus.SCORED, AppStatus.DRAFTED) + ((AppStatus.PENDING_APPROVAL,) if chk.ok else ()):
        a.move(status)
    st.save(a)
    st.log(job.dedup_key, "manual_add", url)
    if not chk.ok:
        typer.echo("letter needs fixing, kept as draft:\n" + chk.summary())
    typer.echo(f"added, pending approval: {job.dedup_key}")


@app.command()
def contacts_preview(file: str = "data/contacts.csv", limit: int = 30) -> None:
    """List which companies of the directory would be targeted (names and cities only)."""
    from agent.contacts import load, load_cfg, select
    for r in select(load(file), load_cfg(), limit):
        typer.echo(f"{r['company_name'].strip()[:45]:45s} {r['city'].strip():12s} {r.get('role','')[:30]}")


@app.command()
def import_contacts(file: str = "data/contacts.csv", limit: int = 30) -> None:
    """Queue targeted spontaneous applications (pending approval; nothing is sent)."""
    from agent.contacts import load, load_cfg, select, to_job
    from agent.drafting import draft_spontaneous
    from agent.models import Score
    s = get_settings()
    _real_llm(s)
    _, llm = build(s)
    st = _store(s)
    seen = st.seen_keys()
    profile = Path("config/profile.md").read_text()
    n = 0
    for r in select(load(file), load_cfg(), limit):
        job = to_job(r)
        if job.dedup_key in seen:
            continue
        a = Application(job=job, score=Score(value=70, reasons=["targeted directory import"]))
        a.draft = draft_spontaneous(llm, profile, job)
        from agent.sender import cv_for
        from agent.validate import check_document
        chk = check_document(a.draft, job, profile, cv_for(job, s))
        a.doc_check = chk.summary()
        for status in (AppStatus.SCORED, AppStatus.DRAFTED) + ((AppStatus.PENDING_APPROVAL,) if chk.ok else ()):
            a.move(status)
        st.save(a)
        st.log(job.dedup_key, "contacts_import", job.company)
        n += 1
    typer.echo(f"queued {n} spontaneous applications for approval")


@app.command()
def validate_all() -> None:
    """Run the document validator on every pending/approved application (read-only, prints a report)."""
    from agent.sender import cv_for, load_profile
    from agent.validate import check_document
    s = get_settings()
    st = _store(s)
    bad = 0
    for status in (AppStatus.PENDING_APPROVAL, AppStatus.APPROVED, AppStatus.DRAFTED):
        for a in st.by_status(status):
            chk = check_document(a.draft, a.job, load_profile(), cv_for(a.job, s))
            st.set_fields(a.job.dedup_key, doc_check=chk.summary())
            if not chk.ok:
                bad += 1
                typer.echo(f"[{status.value}] {a.job.dedup_key} {a.job.company}: " + "; ".join(chk.errors))
    typer.echo(f"{bad} application(s) with blocking errors")


@app.command()
def redraft() -> None:
    """Regenerate letters of pending applications and of 'drafted' ones (blocked by validation / emptied by remediation).
    A letter only reaches pending_approval after the document validator accepts it."""
    from agent.drafting import draft_letter, draft_spontaneous
    from agent.sender import cv_for, load_profile
    from agent.validate import check_document
    s = get_settings()
    _real_llm(s)
    _, llm = build(s)
    st = _store(s)
    profile = load_profile()
    n = moved = 0
    for a in st.pending() + st.by_status(AppStatus.DRAFTED):
        a.draft = (draft_spontaneous if a.job.source == "contacts" else draft_letter)(llm, profile, a.job)
        chk = check_document(a.draft, a.job, profile, cv_for(a.job, s))
        a.doc_check = chk.summary()
        if a.status == AppStatus.DRAFTED and chk.ok:
            a.move(AppStatus.PENDING_APPROVAL)
            moved += 1
        elif a.status == AppStatus.PENDING_APPROVAL and not chk.ok:
            st.set_fields(a.job.dedup_key, doc_check=a.doc_check)  # stays pending; dashboard blocks approval
        st.save(a)
        n += 1
    typer.echo(f"redrafted {n}, {moved} moved to pending_approval after validation")


@app.command()
def approve(key: str) -> None:
    """Approve a pending application by its key (source:external_id)."""
    st = _store(get_settings())
    a = st.get(key)
    if not a:
        raise typer.Exit("unknown key")
    from agent.sender import cv_for, load_profile
    from agent.validate import check_document
    chk = check_document(a.draft, a.job, load_profile(), cv_for(a.job, get_settings()))
    if not chk.ok:
        typer.echo("refused: " + chk.summary(), err=True)
        raise typer.Exit(1)
    a.move(AppStatus.APPROVED)
    st.save(a)
    typer.echo("approved")


@app.command()
def send() -> None:
    """Send approved applications that have a contact email. Honors DRY_RUN and the daily cap."""
    from agent.providers.smtp import GmailSMTP
    from agent.sender import send_approved
    s = get_settings()
    mail = GmailSMTP(s.gmail_address, s.gmail_app_password) if not s.dry_run else MockMail()
    for line in send_approved(_store(s), s, mail):
        typer.echo(line)


@app.command()
def mail_sync(days: int = 30) -> None:
    """Read Gmail (read-only), classify recruiter replies, match them to applications, schedule follow-ups.
    Never sends anything."""
    from agent import recruitment
    s = get_settings()
    if not (s.gmail_address and s.gmail_app_password):
        typer.echo("Gmail credentials missing", err=True)
        raise typer.Exit(1)
    st = _store(s)
    msgs = recruitment.fetch_recent(s.gmail_address, s.gmail_app_password, days)
    typer.echo(f"mail-sync: {recruitment.sync(st, msgs)}")
    due = recruitment.schedule_followups(st)
    for d in due:
        typer.echo(f"follow-up due (draft it, YOU send it): {d['company']} stage {d['stage']} since {d['due']:%Y-%m-%d}")


@app.command()
def prepare(key: str) -> None:
    """Show the complete application package for one offer and say whether it is ready. NEVER sends."""
    from pathlib import Path as P
    from agent.sender import cv_for, load_profile
    from agent.validate import check_document
    s = get_settings()
    a = _store(s).get(key)
    if not a:
        raise typer.Exit("unknown key")
    cvs = cv_for(a.job, s)
    chk = check_document(a.draft, a.job, load_profile(), cvs)
    gates = {
        "offre ouverte (verifiee a la main sur l'URL)": None,
        "score >= 80": (a.score.value if a.score else 0) >= 80,
        "statut ni rejete ni echoue": a.status not in (AppStatus.REJECTED, AppStatus.FAILED),
        "lettre validee": chk.ok,
        "destinataire present": bool(a.job.contact_email),
        "CV joint existe": bool(cvs),
    }
    typer.echo(f"{a.job.company} - {a.job.title}\n{a.job.url}\nstatut={a.status.value} score={a.score.value if a.score else '-'}")
    typer.echo(f"destinataire: {a.job.contact_email or 'AUCUN (candidature par portail)'}")
    typer.echo("pieces jointes: " + (", ".join(f"{P(c).name} ({P(c).stat().st_size // 1024} Ko)" for c in cvs) or "AUCUNE"))
    typer.echo("\n--- LETTRE ---\n" + a.draft + "\n--- VALIDATION ---\n" + chk.summary())
    for g, v in gates.items():
        typer.echo(f"[{'?' if v is None else 'x' if v else ' '}] {g}")
    typer.echo("\nRien n'est envoye. Pour continuer : agent approve KEY, puis DRY_RUN=false agent send (apres ton accord explicite).")


@app.command()
def followup_done(key: str) -> None:
    """Record that YOU sent a follow-up for this application (so none is scheduled twice)."""
    st = _store(get_settings())
    if not st.get(key):
        raise typer.Exit("unknown key")
    st.log(key, "followup_done", "manual")
    typer.echo("recorded")


report_app = typer.Typer(help="Daily activity report (read-only information e-mailed to your own Gmail).",
                         invoke_without_command=True)
app.add_typer(report_app, name="report")


@report_app.callback()
def report_summary(ctx: typer.Context) -> None:
    """Without a subcommand: the one-line daily summary (pending approvals, sent today, LLM calls)."""
    if ctx.invoked_subcommand:
        return
    s = get_settings()
    st = _store(s)
    typer.echo(f"pending={len(st.pending())} sent_today={st.count_today('sent')} "
               f"llm_calls_today={st.count_today('llm_call')} cost_usd=0.00 (free tiers)")


def _day(date_s: str | None):
    from datetime import date as _d

    from agent.report import local_today
    return _d.fromisoformat(date_s) if date_s else local_today()


def _report_store(s):
    # report commands never create or alter the schema implicitly: a missing table is a clear error, not a silent migration
    st = Store(s.database_url or "sqlite:///agent.db", auto_migrate=False)
    if 4 not in (st._versions() or set()):
        typer.echo("REFUSED: report tables are missing. Run `agent migrate` first.", err=True)
        raise typer.Exit(1)
    return st


@report_app.command("daily")
def report_daily(date: str = typer.Option(None, help="YYYY-MM-DD (Africa/Casablanca day); default today")) -> None:
    """Generate the report and print it as text. Sends nothing, writes nothing."""
    from agent.report import collect, render_text
    s = get_settings()
    typer.echo(render_text(collect(_report_store(s), _day(date), None, s.min_score)))


@report_app.command("preview")
def report_preview(date: str = typer.Option(None), out: str = typer.Option("data/report_preview", help="path prefix for .html/.txt")) -> None:
    """Write the HTML and plain-text versions to files for inspection. Sends nothing."""
    from pathlib import Path

    from agent.report import collect, render_html, render_text
    s = get_settings()
    r = collect(_report_store(s), _day(date), None, s.min_score)
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out + ".html").write_text(render_html(r), encoding="utf-8")
    Path(out + ".txt").write_text(render_text(r), encoding="utf-8")
    typer.echo(f"wrote {out}.html and {out}.txt (status={r['status']['value']}, partial={r['partial']})")


@report_app.command("send")
def report_send(date: str = typer.Option(None), after: str = typer.Option(None, help="HH:MM Casablanca: skip before this local time"),
                force: bool = typer.Option(False, help="resend even if sent / needs_review (human decision)")) -> None:
    """E-mail the report to your own Gmail, at most once per day (duplicate-protected, bounded retries)."""
    from agent.providers.smtp import GmailSMTP
    from agent.report import deliver, local_now, make_sent_verifier, mask
    s = get_settings()
    to = (s.report_recipient or s.gmail_address).strip()
    if not to or not s.gmail_address or not s.gmail_app_password:
        typer.echo("REFUSED: GMAIL_ADDRESS / GMAIL_APP_PASSWORD not configured.", err=True)
        raise typer.Exit(1)
    if to.lower() != s.gmail_address.strip().lower():
        typer.echo("REFUSED: the report may only be sent to the configured Gmail account.", err=True)
        raise typer.Exit(1)
    ln = local_now()
    if after:
        hh, mm = (int(x) for x in after.split(":"))
        if (ln.hour, ln.minute) < (hh, mm):
            typer.echo(f"skipped: local time {ln:%H:%M} is before {after} ({'Africa/Casablanca'})")
            return
    st = _report_store(s)
    out = deliver(st, GmailSMTP(s.gmail_address, s.gmail_app_password), to, _day(date), force=force,
                  verify_sent=make_sent_verifier(s.gmail_address, s.gmail_app_password))
    typer.echo(f"report {out.code} to {mask(to)} (attempts={out.attempts}) {out.detail}".strip())
    if not out.ok:
        raise typer.Exit(1)   # visible as a failed GitHub Actions job


@report_app.command("history")
def report_history(limit: int = 15) -> None:
    """Delivery history of the daily reports."""
    from agent.report import history
    s = get_settings()
    for r in history(_report_store(s), limit):
        typer.echo(f"{r['report_date']} {r['status']:<12} day={r['day_status']:<8} partial={r['partial']} found={r['discovered']} "
                   f"relevant={r['relevant']} awaiting={r['awaiting']} recruiter={r['recruiter_msgs']} errors={r['errors']} "
                   f"tries={r['attempts']} sent={r['sent_at'] or '-'}")


@app.command()
def test_mail() -> None:
    """Send one test email to your own address (never to third parties)."""
    from agent.providers.smtp import GmailSMTP
    s = get_settings()
    GmailSMTP(s.gmail_address, s.gmail_app_password).send(
        s.gmail_address, "internship-agent : test d'envoi", "Test SMTP reussi. Aucun employeur n'a ete contacte.", [])
    typer.echo(f"test email sent to {s.gmail_address}")


@app.command()
def digest() -> None:
    """Email yourself the best pending offers (once per day, only to your own address)."""
    from agent.providers.smtp import GmailSMTP
    s = get_settings()
    st = _store(s)
    pend = st.pending()[:10]
    if not pend or st.count_today("digest_sent"):
        typer.echo("no digest to send")
        return
    lines = [f"{a.score.value:3d}  {a.job.company} - {a.job.title}\n     {a.job.url}" for a in pend]
    body = (f"{len(st.pending())} candidature(s) a valider. Les meilleures :\n\n" + "\n".join(lines)
            + f"\n\nTableau de bord : {s.dashboard_url}\n")
    GmailSMTP(s.gmail_address, s.gmail_app_password).send(s.gmail_address, "internship-agent : offres a valider", body, [])
    st.log("-", "digest_sent", str(len(pend)))
    typer.echo(f"digest sent to {s.gmail_address}")


if __name__ == "__main__":
    app()
