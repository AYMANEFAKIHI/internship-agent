"""Daily report: everything mocked. No SMTP, no IMAP, no network, no application is ever sent."""
import json
from datetime import UTC, date, datetime, timedelta
from email.message import EmailMessage

import pytest
from agent import recruitment as R
from agent import report as RP
from agent.models import AppStatus, Application, Job, Score
from agent.store import Store

DAY = date(2026, 12, 20)
TO = "me@gmail.com"


class Mailer:
    def __init__(self, fail=0):
        self.sent, self.fail = [], fail

    def send(self, to, subject, body, attachments=None, html=None, headers=None):
        if self.fail > 0:
            self.fail -= 1
            raise OSError("smtp down password=SECRETPW user me@gmail.com")
        self.sent.append(dict(to=to, subject=subject, body=body, html=html, headers=headers))


def mk(tmp_path):
    return Store(f"sqlite:///{tmp_path}/r.db")


def noon_utc(day=DAY):
    s, e = RP.day_window(day)
    return s + (e - s) / 2


def add_run(st, status="ok", stats=None, when=None, error=""):
    rid = st.start_run()
    st.finish_run(rid, status, stats or {"fetched": 10, "new": 4, "scored": 3, "ineligible": 1}, error)
    if when:  # move the run into the wanted instant
        from sqlalchemy import text
        with st.engine.begin() as c:
            c.execute(text("update runs set started=:w where id=:i"), {"w": when.replace(tzinfo=None).isoformat(sep=" ", timespec="microseconds"), "i": rid})
    return rid


def add_app(st, n, status=AppStatus.PENDING_APPROVAL, score=80, source="greenhouse:acme", draft="x" * 600, email=None):
    a = Application(job=Job(source=source, external_id=str(n), title=f"Intern {n}", company=f"Co{n}", url=f"https://e.x/{n}",
                            location="Rabat", contact_email=email), status=status, score=Score(value=score), draft=draft)
    st.save(a)
    return a


# ---- day boundaries -------------------------------------------------------------------------------
def test_day_window_is_exactly_24h_local_midnight_to_midnight():
    s, e = RP.day_window(DAY)
    z = RP.tz()
    assert s.astimezone(z).strftime("%H:%M") == "00:00" and e.astimezone(z).strftime("%H:%M") == "00:00"
    assert e - s == timedelta(hours=24)
    assert s.astimezone(z).date() == DAY and e.astimezone(z).date() == DAY + timedelta(days=1)

def test_offset_follows_tzdata_for_each_date_not_a_constant():
    # whatever tzdata says (+00 or +01), the window must equal local midnight for that date
    for d in (date(2027, 2, 1), date(2027, 3, 20), date(2027, 7, 1)):
        s, _ = RP.day_window(d)
        assert s.astimezone(RP.tz()).hour == 0 and s.astimezone(RP.tz()).date() == d

def test_events_outside_the_window_are_ignored(tmp_path):
    st = mk(tmp_path)
    s, e = RP.day_window(DAY)
    add_run(st, when=s - timedelta(minutes=1))      # previous day
    add_run(st, when=e)                              # next day (end is exclusive)
    r = RP.collect(st, DAY, e + timedelta(hours=1))
    assert r["metrics"]["runs"] == 0 and r["status"]["value"] == "failed"


# ---- status: empty day vs failure vs zero --------------------------------------------------------
def test_empty_day_still_produces_a_report_and_says_the_workflow_did_not_report(tmp_path):
    st = mk(tmp_path)
    r = RP.collect(st, DAY, noon_utc())
    assert r["status"]["value"] == "failed"
    t = RP.render_text(r)
    assert "NOT a zero-result day" in t and "RECOMMENDED NEXT ACTIONS" in t

def test_successful_zero_result_run_is_ok_not_failed(tmp_path):
    st = mk(tmp_path)
    add_run(st, "ok", {"fetched": 0, "new": 0}, when=noon_utc())
    r = RP.collect(st, DAY, noon_utc() + timedelta(hours=1))
    assert r["status"]["value"] == "ok" and any("fetched 0" in p for p in r["problems"])

def test_failed_run_only_is_failed_and_degraded_when_mixed(tmp_path):
    st = mk(tmp_path)
    add_run(st, "failed", error="RuntimeError: boom", when=noon_utc())
    assert RP.collect(st, DAY, noon_utc() + timedelta(hours=1))["status"]["value"] == "failed"
    add_run(st, "ok", when=noon_utc() + timedelta(minutes=30))
    r = RP.collect(st, DAY, noon_utc() + timedelta(hours=1))
    assert r["status"]["value"] == "degraded" and any("boom" in p for p in r["problems"])

def test_multiple_runs_are_aggregated(tmp_path):
    st = mk(tmp_path)
    add_run(st, "ok", {"fetched": 10, "new": 4}, when=noon_utc())
    add_run(st, "ok", {"fetched": 5, "new": 2}, when=noon_utc() + timedelta(hours=1))
    m = RP.collect(st, DAY, noon_utc() + timedelta(hours=2))["metrics"]
    assert (m["runs"], m["fetched"], m["discovered"]) == (2, 15, 6)


# ---- partial day ----------------------------------------------------------------------------------
def test_partial_day_is_labelled_and_complete_day_is_not(tmp_path):
    st = mk(tmp_path)
    add_run(st, when=noon_utc())
    part = RP.collect(st, DAY, noon_utc() + timedelta(hours=7))
    assert part["partial"] and "PARTIAL DAY" in RP.render_text(part) and "Partial day" in RP.render_html(part)
    done = RP.collect(st, DAY, RP.day_window(DAY)[1] + timedelta(minutes=5))
    assert not done["partial"] and "PARTIAL DAY" not in RP.render_text(done)


# ---- content --------------------------------------------------------------------------------------
def test_best_opportunities_and_pending_counts(tmp_path):
    st = mk(tmp_path)
    for n, sc in ((1, 70), (2, 95), (3, 80)):
        add_app(st, n, score=sc)
        st.log(f"greenhouse:acme:{n}", "pending_approval", "u")
    add_run(st, when=noon_utc())
    r = RP.collect(st, DAY, noon_utc() + timedelta(hours=1))
    assert [b["score"] for b in r["best"]] == [95, 80, 70] and r["metrics"]["awaiting_approval"] == 3

def test_recruiter_inbox_uses_classification_and_never_bodies(tmp_path):
    st = mk(tmp_path)
    a = Application(job=Job(source="contacts", external_id="1", title="Candidature", company="ACME TECH", url="u",
                            contact_email="rh@acme.ma"), status=AppStatus.SENT, draft="x")
    st.save(a); st.log("contacts:1", "sent", "x")
    m = EmailMessage()
    m["From"], m["To"], m["Subject"], m["Message-ID"] = "rh@acme.ma", TO, "Entretien ACME TECH", "<q@x>"
    m["Date"] = noon_utc().strftime("%a, %d %b %Y %H:%M:%S +0000")
    m.set_content("Nous vous invitons à un entretien le 22 décembre à 10h30. SECRET-BODY-TOKEN-12345 mon numéro 0600000000")
    R.sync(st, [R.parse_message(m.as_bytes())])
    add_run(st, when=noon_utc())
    r = RP.collect(st, DAY, noon_utc() + timedelta(hours=2))
    assert r["metrics"]["recruiter_by_category"] == {"interview": 1}
    t, h = RP.render_text(r), RP.render_html(r)
    for out in (t, h):
        assert "SECRET-BODY-TOKEN" not in out and "0600000000" not in out and "interview" in out
    assert any("interview" in x for x in r["actions"])

def test_no_secrets_cv_or_phone_in_report(tmp_path, monkeypatch):
    monkeypatch.setenv("GMAIL_APP_PASSWORD", "abcd efgh ijkl mnop")
    st = mk(tmp_path); add_run(st, when=noon_utc())
    r = RP.collect(st, DAY, noon_utc())
    blob = RP.render_text(r) + RP.render_html(r) + json.dumps(r)
    assert "abcd" not in blob and "cv_fr" not in blob and "@gmail.com" not in blob

def test_html_is_escaped_and_has_text_fallback(tmp_path):
    st = mk(tmp_path)
    add_app(st, 1); st.log("greenhouse:acme:1", "pending_approval", "u")
    a = Application(job=Job(source="x", external_id="9", title="<script>alert(1)</script>", company="Evil&Co", url="https://e.x/9\"onload=1",
                            location="R"), status=AppStatus.PENDING_APPROVAL, score=Score(value=99), draft="x")
    st.save(a); st.log("x:9", "pending_approval", "u"); add_run(st, when=noon_utc())
    h = RP.render_html(RP.collect(st, DAY, noon_utc()))
    assert "<script>alert" not in h and "&lt;script&gt;" in h and '9"onload' not in h and "&quot;onload" in h
    assert RP.render_text(RP.collect(st, DAY, noon_utc()))


# ---- delivery: duplicate prevention ---------------------------------------------------------------
def test_sent_once_then_duplicate(tmp_path):
    st, m = mk(tmp_path), Mailer()
    add_run(st, when=noon_utc())
    o1 = RP.deliver(st, m, TO, DAY, noon_utc(), sleep=lambda s: None)
    o2 = RP.deliver(st, m, TO, DAY, noon_utc() + timedelta(hours=1), sleep=lambda s: None)
    assert o1.code == "sent" and o2.code == "duplicate" and len(m.sent) == 1
    sent = m.sent[0]
    assert sent["subject"] == "[Internship Agent] Daily Report — 2026-12-20" and sent["html"] and sent["body"]
    assert sent["headers"]["X-Agent-Report-Id"].startswith("daily:2026-12-20:")
    ev = [r[0] for r in st.engine.connect().exec_driver_sql("select event from events where dedup_key like 'daily:%'")]
    assert ev == ["report_attempted", "report_sent"]

def test_other_day_or_other_recipient_is_a_different_report():
    assert RP.report_id(DAY, "a@x.com") != RP.report_id(DAY + timedelta(days=1), "a@x.com")
    assert RP.report_id(DAY, "a@x.com") != RP.report_id(DAY, "b@x.com")
    assert RP.report_id(DAY, "A@x.com") == RP.report_id(DAY, " a@x.com ")

def test_concurrent_claim_only_one_sends(tmp_path):
    st, m = mk(tmp_path), Mailer()
    now = noon_utc()
    # a fresh 'sending' claim by another run
    with st.engine.begin() as c:
        c.execute(RP.report_deliveries.insert().values(report_id=RP.report_id(DAY, TO), status="sending", attempts=1, claimed_at=now))
    o = RP.deliver(st, m, TO, DAY, now + timedelta(minutes=2), sleep=lambda s: None)
    assert o.code == "in_progress" and not m.sent


# ---- crash window: SMTP accepted but state not recorded --------------------------------------------
def _stale(st, now):
    with st.engine.begin() as c:
        c.execute(RP.report_deliveries.insert().values(report_id=RP.report_id(DAY, TO), status="sending", attempts=1,
                                                       claimed_at=now - timedelta(hours=1)))

def test_stale_claim_found_in_sent_folder_is_recovered_without_resend(tmp_path):
    st, m = mk(tmp_path), Mailer(); now = noon_utc(); _stale(st, now)
    o = RP.deliver(st, m, TO, DAY, now, verify_sent=lambda mid: True, sleep=lambda s: None)
    assert o.code == "recovered" and not m.sent

def test_stale_claim_unverifiable_is_not_resent(tmp_path):
    st, m = mk(tmp_path), Mailer(); now = noon_utc(); _stale(st, now)
    o = RP.deliver(st, m, TO, DAY, now, verify_sent=lambda mid: None, sleep=lambda s: None)
    assert o.code == "needs_review" and not o.ok and not m.sent
    assert RP.deliver(st, m, TO, DAY, now, sleep=lambda s: None).code == "needs_review"        # stays blocked
    assert RP.deliver(st, m, TO, DAY, now, force=True, sleep=lambda s: None).code == "sent"    # human override

def test_stale_claim_not_in_sent_folder_is_resent_once(tmp_path):
    st, m = mk(tmp_path), Mailer(); now = noon_utc(); _stale(st, now)
    assert RP.deliver(st, m, TO, DAY, now, verify_sent=lambda mid: False, sleep=lambda s: None).code == "sent"
    assert len(m.sent) == 1


# ---- failures, retry, backoff, bound ---------------------------------------------------------------
def test_smtp_failure_retries_with_backoff_then_succeeds(tmp_path):
    st, m, waits = mk(tmp_path), Mailer(fail=2), []
    o = RP.deliver(st, m, TO, DAY, noon_utc(), sleep=waits.append)
    assert o.code == "sent" and o.attempts == 3 and waits == [5, 10] and len(m.sent) == 1

def test_persistent_failure_is_recorded_scheduled_and_bounded(tmp_path):
    st, m = mk(tmp_path), Mailer(fail=99)
    now = noon_utc()
    o = RP.deliver(st, m, TO, DAY, now, sleep=lambda s: None)
    assert o.code == "failed" and not o.ok
    row = RP._row(st, RP.report_id(DAY, TO))
    assert row["status"] == "retry" and row["attempts"] == 3 and row["next_attempt_at"]
    assert "SECRETPW" not in row["last_error"] and "me@gmail.com" not in row["last_error"]     # scrubbed
    assert RP.deliver(st, m, TO, DAY, now + timedelta(minutes=1), sleep=lambda s: None).code == "not_due"
    o2 = RP.deliver(st, m, TO, DAY, now + timedelta(hours=5), sleep=lambda s: None)
    assert o2.code == "failed" and RP._row(st, RP.report_id(DAY, TO))["status"] == "failed" and o2.attempts == RP.MAX_TOTAL_ATTEMPTS
    assert RP.deliver(st, m, TO, DAY, now + timedelta(days=1), sleep=lambda s: None).code == "exhausted"
    ev = [r[0] for r in st.engine.connect().exec_driver_sql("select event from events where dedup_key like 'daily:%'")]
    assert ev.count("report_attempted") == 6 and ev.count("report_failed") == 6 and "report_sent" not in ev

def test_recovery_after_failure_sends_exactly_once(tmp_path):
    st, now = mk(tmp_path), noon_utc()
    RP.deliver(st, Mailer(fail=99), TO, DAY, now, sleep=lambda s: None)
    m = Mailer()
    assert RP.deliver(st, m, TO, DAY, now + timedelta(hours=1), sleep=lambda s: None).code == "sent"
    assert RP.deliver(st, m, TO, DAY, now + timedelta(hours=2), sleep=lambda s: None).code == "duplicate" and len(m.sent) == 1


# ---- the report never touches applications ---------------------------------------------------------
def test_report_sends_no_application_and_changes_no_status(tmp_path):
    st, m = mk(tmp_path), Mailer()
    add_app(st, 1, AppStatus.APPROVED, source="contacts", draft="75", email="rh@acme.ma")
    add_app(st, 2); add_run(st, when=noon_utc())
    before = st.engine.connect().exec_driver_sql("select dedup_key,status,draft from applications order by 1").fetchall()
    RP.deliver(st, m, TO, DAY, noon_utc(), sleep=lambda s: None)
    after = st.engine.connect().exec_driver_sql("select dedup_key,status,draft from applications order by 1").fetchall()
    assert before == after and [x["to"] for x in m.sent] == [TO]
    assert any("invalid/short draft" in p for p in RP.collect(st, DAY, noon_utc())["problems"])
    ev = [r[0] for r in st.engine.connect().exec_driver_sql("select event from events")]
    assert "sent" not in ev and "approved" not in ev


# ---- CLI ---------------------------------------------------------------------------------------------
def test_cli_refuses_foreign_recipient_and_missing_tables(monkeypatch, tmp_path):
    from agent.cli import app
    from typer.testing import CliRunner
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/c.db")
    monkeypatch.setenv("GMAIL_ADDRESS", TO); monkeypatch.setenv("GMAIL_APP_PASSWORD", "pw")
    monkeypatch.setenv("REPORT_RECIPIENT", "boss@else.com")
    r = CliRunner().invoke(app, ["report", "send"])
    assert r.exit_code == 1 and "configured Gmail" in r.output
    monkeypatch.delenv("REPORT_RECIPIENT")
    r = CliRunner().invoke(app, ["report", "send"])
    assert r.exit_code == 1 and "agent migrate" in r.output          # no silent migration from a report command

def test_cli_daily_preview_history_and_gate(monkeypatch, tmp_path):
    from agent.cli import app
    from typer.testing import CliRunner
    url = f"sqlite:///{tmp_path}/c.db"
    monkeypatch.setenv("DATABASE_URL", url); monkeypatch.setenv("GMAIL_ADDRESS", TO); monkeypatch.setenv("GMAIL_APP_PASSWORD", "pw")
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    Store(url)
    cr = CliRunner()
    d = cr.invoke(app, ["report", "daily", "--date", "2026-12-19"])
    assert d.exit_code == 0 and "Daily Report — 2026-12-19" in d.output and "PARTIAL" not in d.output
    p = cr.invoke(app, ["report", "preview", "--date", "2026-12-19", "--out", str(tmp_path / "pv")])
    assert p.exit_code == 0 and (tmp_path / "pv.html").exists() and (tmp_path / "pv.txt").exists()
    h = cr.invoke(app, ["report", "history"])
    assert h.exit_code == 0
    g = cr.invoke(app, ["report", "send", "--after", "23:59", "--date", "2026-12-20"])
    assert g.exit_code == 0 and ("skipped" in g.output or "report" in g.output)
    assert cr.invoke(app, ["report"]).exit_code == 0       # legacy one-line summary still works
