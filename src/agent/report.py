"""Daily activity report: collect -> render (HTML + text) -> deliver once, with persistent state.

Read-only with respect to applications: nothing here approves, submits or replies to anyone. The only mail this module can
send is the report itself, to the account configured in the environment (the same Gmail address the agent already uses).

Delivery state machine (table report_deliveries, one row per report id = date + recipient):

    (none) -> sending -> sent
                  |-> retry (bounded exponential backoff) -> sending ... -> failed (attempt budget spent)
                  |-> needs_review   (a crash may have happened AFTER the SMTP server accepted the message: see deliver())
"""
from __future__ import annotations

import hashlib
import html as _html
import imaplib
import json
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import Column, DateTime, Integer, String, Table, Text, func, select, text, update
from sqlalchemy.exc import IntegrityError

from agent.errors import safe_error
from agent.store import apps, events, md, runs

TZ_NAME = "Africa/Casablanca"
SUBJECT_PREFIX = "[Internship Agent] Daily Report — "
MAX_TOTAL_ATTEMPTS = 6          # across all workflow runs of the same report
IN_PROCESS_ATTEMPTS = 3         # inside one `agent report send`
BACKOFF_BASE_S = 5              # 5s, 10s inside a run
RETRY_BASE_MIN = 15             # 15, 30, 60, 120... minutes between workflow runs, capped at 4h
STALE_CLAIM_MIN = 15            # a "sending" claim older than this is considered abandoned

report_deliveries = Table(
    "report_deliveries", md,
    Column("report_id", String, primary_key=True), Column("report_date", String, index=True),
    Column("recipient_hash", String), Column("status", String), Column("attempts", Integer, default=0),
    Column("partial", Integer, default=0), Column("day_status", String),
    Column("discovered", Integer, default=0), Column("relevant", Integer, default=0), Column("awaiting", Integer, default=0),
    Column("recruiter_msgs", Integer, default=0), Column("errors", Integer, default=0),
    Column("created", DateTime(timezone=True)), Column("claimed_at", DateTime(timezone=True)),
    Column("sent_at", DateTime(timezone=True)), Column("next_attempt_at", DateTime(timezone=True)),
    Column("message_id", String), Column("last_error", Text))


def tz() -> ZoneInfo:
    return ZoneInfo(TZ_NAME)


def _utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def local_now(now: datetime | None = None) -> datetime:
    return (_utc(now) or datetime.now(UTC)).astimezone(tz())


def local_today(now: datetime | None = None) -> date:
    return local_now(now).date()


def day_window(day: date) -> tuple[datetime, datetime]:
    """[start, end) of a calendar day in Africa/Casablanca, as UTC instants. The offset is read from tzdata for that
    date, so a day touched by the Ramadan clock change is still exactly midnight to midnight local time."""
    z = tz()
    start = datetime.combine(day, time(0, 0), tzinfo=z)
    end = datetime.combine(day + timedelta(days=1), time(0, 0), tzinfo=z)
    return start.astimezone(UTC), end.astimezone(UTC)


def report_id(day: date, recipient: str) -> str:
    return f"daily:{day.isoformat()}:{hashlib.sha256(recipient.strip().lower().encode()).hexdigest()[:10]}"


def message_id_for(rid: str) -> str:
    return f"<{hashlib.sha256(rid.encode()).hexdigest()[:24]}@internship-agent.report>"


def mask(addr: str) -> str:
    u, _, d = addr.partition("@")
    return f"{u[:1]}***@{d}" if d else "***"


def _short(s: str, n: int) -> str:
    s = re.sub(r"\s+", " ", s or "").strip()
    return s if len(s) <= n else s[: n - 1] + "…"


# ------------------------------------------------------------------------------------------------ collection
def collect(store, day: date, now: datetime | None = None, min_score: int = 60) -> dict:
    """Plain, JSON-able snapshot of one local calendar day. Never includes secrets, CV, phone, or e-mail bodies."""
    import agent.recruitment as rec
    now = _utc(now) or datetime.now(UTC)
    start, end = day_window(day)
    partial = now < end
    upto = min(now, end)
    z = tz()
    loc = lambda d: _utc(d).astimezone(z).strftime("%H:%M") if d else ""  # noqa: E731
    out: dict = {"date": day.isoformat(), "tz": TZ_NAME, "generated_at": now.astimezone(z).strftime("%Y-%m-%d %H:%M"),
                 "partial": partial, "covered_until": upto.astimezone(z).strftime("%H:%M"), "problems": [], "actions": []}
    em = rec.emails
    with store.engine.connect() as c:
        run_rows = c.execute(select(runs).where(runs.c.started >= start, runs.c.started < end).order_by(runs.c.id)).mappings().all()
        ev = {r[0]: r[1] for r in c.execute(select(events.c.event, func.count()).where(events.c.ts >= start, events.c.ts < end)
                                            .group_by(events.c.event)).all()}
        pending = c.execute(select(func.count()).select_from(apps).where(apps.c.status == "pending_approval")).scalar() or 0
        approved = c.execute(select(func.count()).select_from(apps).where(apps.c.status == "approved")).scalar() or 0
        cols = (apps.c.company, apps.c.title, apps.c.score, apps.c.url, apps.c.location)
        best_rows = c.execute(
            select(*cols).where(apps.c.dedup_key.in_(select(events.c.dedup_key).where(
                events.c.event == "pending_approval", events.c.ts >= start, events.c.ts < end)))
            .order_by(apps.c.score.desc()).limit(5)).mappings().all()
        best_is_new = bool(best_rows)
        if not best_rows:
            best_rows = c.execute(select(*cols).where(apps.c.status == "pending_approval")
                                  .order_by(apps.c.score.desc()).limit(5)).mappings().all()
        blocked = c.execute(text("SELECT company, title FROM applications WHERE status='drafted' AND doc_check LIKE 'A CORRIGER%' LIMIT 20")).all()
        bad_approved = c.execute(text("SELECT COUNT(*) FROM applications WHERE status='approved' AND source='contacts' "
                                      "AND length(coalesce(draft,'')) < 500")).scalar() or 0
        due = c.execute(text("SELECT COUNT(*) FROM applications WHERE followup_at IS NOT NULL AND followup_at <= :e "
                             "AND status IN ('sent','applied')"), {"e": end}).scalar() or 0
        mails = c.execute(select(em.c.category, em.c.subject, em.c.received, em.c.dedup_key)
                          .where(em.c.received >= start, em.c.received < end).order_by(em.c.received)).all()
        cos = {r[0]: r[1] for r in c.execute(select(apps.c.dedup_key, apps.c.company)).all()} if mails else {}

    rl, agg, reason = [], {"fetched": 0, "new": 0, "ineligible": 0, "scored": 0, "doc_blocked": 0, "llm_errors": 0}, ""
    for r in run_rows:
        try:
            st = json.loads(r["stats"] or "{}")
        except ValueError:
            st = {}
        for k in agg:
            agg[k] += int(st.get(k, 0) or 0)
        rl.append({"id": r["id"], "at": loc(r["started"]), "status": r["status"], "error": _short(r["error"] or "", 160)})
        reason = st.get("health_reason", "") or reason
    statuses = [r["status"] for r in rl]
    if not rl:
        day_status = "failed"
        why = "no discovery run recorded yet today" if partial else "no discovery run recorded this day"
        out["problems"].append(f"Discovery: {why}. This is NOT a zero-result day: the workflow did not report in.")
    elif "ok" not in statuses and "degraded" not in statuses:
        day_status, why = "failed", "every discovery run failed"
    elif any(s != "ok" for s in statuses):
        day_status, why = "degraded", reason or "at least one run failed or was degraded"
    else:
        day_status, why = "ok", ""
    for r in rl:
        if r["status"] in ("failed", "degraded"):
            out["problems"].append(f"Run #{r['id']} at {r['at']}: {r['status']}" + (f" ({r['error']})" if r["error"] else ""))
    if day_status == "ok" and agg["fetched"] == 0:
        out["problems"].append("Discovery ran successfully but fetched 0 offers (a real zero, not a failure).")

    cat: dict[str, int] = {}
    for m in mails:
        cat[m[0]] = cat.get(m[0], 0) + 1
    out["status"] = {"value": day_status, "reason": why}
    out["runs"] = rl
    out["metrics"] = {
        "runs": len(rl), "discovered": agg["new"], "fetched": agg["fetched"], "ineligible": agg["ineligible"], "scored": agg["scored"],
        "relevant": int(ev.get("pending_approval", 0)), "awaiting_approval": int(pending), "approved_now": int(approved),
        "sent": int(ev.get("sent", 0)), "dry_run_sends": int(ev.get("dry_run_send", 0)),
        "blocked_sends": int(ev.get("send_blocked", 0)), "send_failures": int(ev.get("send_failed", 0)),
        "recruiter_messages": len(mails), "recruiter_by_category": cat,
        "errors": sum(1 for s in statuses if s == "failed") + int(ev.get("send_failed", 0)) + int(ev.get("report_failed", 0)),
    }
    out["best"] = [{"company": _short(b["company"], 60), "title": _short(b["title"], 90), "score": b["score"], "url": b["url"],
                    "location": _short(b["location"] or "", 40)} for b in best_rows]
    out["best_new_today"] = best_is_new
    out["attention"] = {"pending": int(pending), "blocked_drafts": [f"{_short(a, 40)} — {_short(b, 60)}" for a, b in blocked],
                        "followups_due": int(due), "approved_with_invalid_draft": int(bad_approved)}
    out["recruiter"] = [{"at": loc(m[2]), "category": m[0], "company": _short(cos.get(m[3], "") or "", 50), "subject": _short(m[1], 80)}
                        for m in mails[:20]]
    if bad_approved:
        out["problems"].append(f"{bad_approved} approved contact application(s) have an invalid/short draft. The sender re-validates and "
                               f"blocks them; review docs/remediation_75.sql.")
    if ev.get("send_blocked"):
        out["problems"].append(f"{ev['send_blocked']} send(s) were blocked by the pre-send validation today.")
    if agg["llm_errors"]:
        out["problems"].append(f"{agg['llm_errors']} LLM error(s) (quota or outage): remaining offers wait for the next run.")

    acts = []
    if pending:
        acts.append(f"Review and approve/reject {pending} pending application(s) in the dashboard.")
    if blocked:
        acts.append(f"Fix {len(blocked)} blocked draft(s) (agent redraft once the LLM quota is back).")
    for k, label in (("interview", "interview invitation(s)"), ("document_request", "document request(s)")):
        if cat.get(k):
            acts.append(f"Answer {cat[k]} {label} from recruiters (draft replies are in the dashboard; nothing is sent automatically).")
    if due:
        acts.append(f"{due} follow-up(s) due: send manually if you still want to.")
    if day_status != "ok":
        acts.append("Check the GitHub Actions run of the discovery workflow.")
    out["actions"] = acts or ["Nothing requires your attention."]
    return out


# ------------------------------------------------------------------------------------------------ rendering
def subject_for(r: dict) -> str:
    return f"{SUBJECT_PREFIX}{r['date']}"


_KEYS = ("discovered", "ineligible", "scored", "relevant", "awaiting_approval", "approved_now", "sent", "dry_run_sends",
         "blocked_sends", "recruiter_messages", "errors")


def render_text(r: dict) -> str:
    m, st, a = r["metrics"], r["status"], r["attention"]
    L = [subject_for(r), "=" * 60, f"Status: {st['value'].upper()}" + (f" - {st['reason']}" if st["reason"] else "")]
    if r["partial"]:
        L.append(f"PARTIAL DAY: covers 00:00-{r['covered_until']} ({r['tz']}); generated {r['generated_at']}.")
    L += ["", "OVERVIEW",
          f"  {m['runs']} discovery run(s); {m['discovered']} new offer(s) of {m['fetched']} fetched; {m['relevant']} relevant; "
          f"{m['awaiting_approval']} awaiting your approval; {m['recruiter_messages']} recruiter message(s).", "", "KEY METRICS"]
    L += [f"  {k.replace('_', ' '):<22}{m[k]}" for k in _KEYS]
    L += ["", "BEST OPPORTUNITIES" + ("" if r["best_new_today"] else " (pending, none new today)")]
    L += [f"  {b['score']!s:>3}  {b['company']} - {b['title']} [{b['location']}]\n       {b['url']}" for b in r["best"]] or ["  none"]
    L += ["", "APPLICATIONS REQUIRING ATTENTION", f"  pending approval: {a['pending']}", f"  blocked drafts: {len(a['blocked_drafts'])}"]
    L += [f"    - {x}" for x in a["blocked_drafts"][:10]]
    L += [f"  follow-ups due: {a['followups_due']}", "", "RECRUITER INBOX (subjects only)"]
    L += [f"  {x['at']} [{x['category']}] {x['company']}: {x['subject']}" for x in r["recruiter"]] or ["  no recruiter message"]
    L += ["", "PROBLEMS AND WARNINGS"] + ([f"  - {p}" for p in r["problems"]] or ["  none"])
    L += ["", "RECOMMENDED NEXT ACTIONS"] + [f"  - {x}" for x in r["actions"]]
    L += ["", "This report is information only. No application was sent, approved or answered by this report."]
    return "\n".join(L) + "\n"


def render_html(r: dict) -> str:
    e = _html.escape
    m, st, a = r["metrics"], r["status"], r["attention"]
    colour = {"ok": "#1b7f3b", "degraded": "#8a5a00", "failed": "#b00020"}[st["value"]]
    rows = "".join(f"<tr><td>{e(k.replace('_', ' '))}</td><td align=right><b>{m[k]}</b></td></tr>" for k in _KEYS)
    best = "".join(f"<li><b>{b['score']}</b> {e(b['company'])} — {e(b['title'])} <i>{e(b['location'])}</i><br>"
                   f"<a href=\"{e(b['url'], quote=True)}\">{e(b['url'])}</a></li>" for b in r["best"]) or "<li>none</li>"
    mail = "".join(f"<li>{e(x['at'])} <b>{e(x['category'])}</b> {e(x['company'])}: {e(x['subject'])}</li>" for x in r["recruiter"]) \
        or "<li>no recruiter message</li>"
    prob = "".join(f"<li>{e(p)}</li>" for p in r["problems"]) or "<li>none</li>"
    acts = "".join(f"<li>{e(x)}</li>" for x in r["actions"])
    part = (f"<p style='background:#fff3cd;padding:8px'><b>Partial day:</b> covers 00:00–{e(r['covered_until'])} ({e(r['tz'])}), "
            f"generated {e(r['generated_at'])}.</p>") if r["partial"] else ""
    why = (" — " + e(st["reason"])) if st["reason"] else ""
    sub = "" if r["best_new_today"] else " (pending, none new today)"
    return f"""<!doctype html><html><body style="font-family:Arial,sans-serif;max-width:680px;margin:auto;color:#222">
<h2>{e(subject_for(r))}</h2>
<p><b style="color:{colour}">Status: {e(st['value'].upper())}</b>{why}</p>{part}
<h3>Overview</h3><p>{m['runs']} discovery run(s); {m['discovered']} new offer(s) of {m['fetched']} fetched; {m['relevant']} relevant;
{m['awaiting_approval']} awaiting your approval; {m['recruiter_messages']} recruiter message(s).</p>
<h3>Key metrics</h3><table cellpadding=4 style="border-collapse:collapse">{rows}</table>
<h3>Best opportunities{sub}</h3><ol>{best}</ol>
<h3>Applications requiring attention</h3><ul><li>pending approval: {a['pending']}</li><li>blocked drafts: {len(a['blocked_drafts'])}</li>
<li>follow-ups due: {a['followups_due']}</li></ul>
<h3>Recruiter inbox <small>(subjects only)</small></h3><ul>{mail}</ul>
<h3>Problems and warnings</h3><ul>{prob}</ul>
<h3>Recommended next actions</h3><ul>{acts}</ul>
<p style="color:#666;font-size:12px">Information only. No application was sent, approved or answered by this report.</p>
</body></html>"""


# ------------------------------------------------------------------------------------------------ delivery
@dataclass
class Outcome:
    code: str        # sent | duplicate | in_progress | not_due | failed | needs_review | recovered | exhausted
    detail: str = ""
    attempts: int = 0

    @property
    def ok(self) -> bool:
        return self.code in {"sent", "duplicate", "recovered", "not_due", "in_progress"}


def _row(store, rid: str):
    with store.engine.connect() as c:
        return c.execute(select(report_deliveries).where(report_deliveries.c.report_id == rid)).mappings().first()


def _set(store, rid: str, **kw) -> None:
    with store.engine.begin() as c:
        c.execute(update(report_deliveries).where(report_deliveries.c.report_id == rid).values(**kw))


def make_sent_verifier(address: str, password: str):
    """Best-effort, read-only check that a message with our Message-ID is already in the Gmail Sent folder. Used only to
    resolve a crash between 'SMTP accepted' and 'state recorded'. Returns True / False / None (could not verify)."""
    def verify(message_id: str) -> bool | None:
        try:
            box = imaplib.IMAP4_SSL("imap.gmail.com")
            try:
                box.login(address, password.replace(" ", ""))
                typ, _ = box.select('"[Gmail]/Sent Mail"', readonly=True)
                if typ != "OK":
                    return None
                typ, data = box.search(None, "HEADER", "Message-ID", message_id)
                return bool(typ == "OK" and data and data[0].split())
            finally:
                try:
                    box.logout()
                except Exception:  # noqa: BLE001
                    pass
        except Exception:  # noqa: BLE001
            return None
    return verify


def deliver(store, mailer, recipient: str, day: date, now: datetime | None = None, *, force: bool = False,
            sleep=None, verify_sent=None, min_score: int = 60) -> Outcome:
    """Send the daily report for `day` at most once.

    Duplicate prevention, in layers:
      1. report id = date + recipient hash; a row in `sent` state is final (duplicate -> no mail).
      2. The claim is a conditional UPDATE / INSERT (one winner, even with two workflows racing).
      3. The attempt counter is persisted BEFORE talking to SMTP; the Message-ID is deterministic.
      4. Honest limit: if the process dies after SMTP accepted the message but before `sent` is written, the row stays
         `sending`. After STALE_CLAIM_MIN minutes the next run looks for our Message-ID in the Gmail Sent folder (read-only):
         found -> marked sent (recovered); not found -> resent; cannot verify -> `needs_review` and NO resend until a human
         runs `agent report send --force`. A missing report is preferred to a duplicate."""
    import time as _time
    sleep = sleep or _time.sleep
    now = _utc(now) or datetime.now(UTC)
    rid = report_id(day, recipient)
    mid = message_id_for(rid)
    row = _row(store, rid)

    if row and row["status"] == "sent" and not force:
        return Outcome("duplicate", f"already sent at {row['sent_at']}", row["attempts"])
    if row and row["status"] == "failed" and (row["attempts"] or 0) >= MAX_TOTAL_ATTEMPTS and not force:
        return Outcome("exhausted", "attempt budget spent; use --force after fixing the cause", row["attempts"])
    if row and row["status"] == "needs_review" and not force:
        return Outcome("needs_review", "delivery state unknown after a crash; check Gmail Sent, then --force if missing", row["attempts"])
    nxt = _utc(row["next_attempt_at"]) if row else None
    if row and row["status"] == "retry" and not force and nxt and nxt > now:
        return Outcome("not_due", f"next attempt after {nxt.isoformat()}", row["attempts"])
    if row and row["status"] == "sending" and not force:
        claimed = _utc(row["claimed_at"]) or now
        if now - claimed < timedelta(minutes=STALE_CLAIM_MIN):
            return Outcome("in_progress", "another run is sending this report", row["attempts"])
        found = verify_sent(mid) if verify_sent else None
        if found is True:
            _set(store, rid, status="sent", sent_at=claimed, last_error="")
            store.log(rid, "report_sent", "recovered: found in Gmail Sent after an interrupted run")
            return Outcome("recovered", "message was already delivered", row["attempts"])
        if found is None:
            _set(store, rid, status="needs_review", last_error="abandoned claim; Sent folder could not be checked")
            store.log(rid, "report_failed", "needs_review: abandoned claim, delivery unknown")
            return Outcome("needs_review", "abandoned claim and Sent folder unreadable; not resending automatically", row["attempts"])
        # found is False -> the earlier attempt never reached the server: safe to resend

    data = collect(store, day, now, min_score)
    base = dict(report_date=day.isoformat(), recipient_hash=rid.rsplit(":", 1)[1], partial=int(data["partial"]),
                day_status=data["status"]["value"], discovered=data["metrics"]["discovered"], relevant=data["metrics"]["relevant"],
                awaiting=data["metrics"]["awaiting_approval"], recruiter_msgs=data["metrics"]["recruiter_messages"],
                errors=data["metrics"]["errors"], message_id=mid)
    if row is None:   # claim: exactly one winner
        try:
            with store.engine.begin() as c:
                c.execute(report_deliveries.insert().values(report_id=rid, status="sending", attempts=0, created=now, claimed_at=now, **base))
        except IntegrityError:
            return Outcome("in_progress", "lost the claim race to another run")
    else:
        with store.engine.begin() as c:
            n = c.execute(update(report_deliveries).where(report_deliveries.c.report_id == rid,
                                                          report_deliveries.c.status == row["status"])
                          .values(status="sending", claimed_at=now, **base)).rowcount
        if n != 1:
            return Outcome("in_progress", "lost the claim race to another run")

    subject, text_body, html_body = subject_for(data), render_text(data), render_html(data)
    headers = {"Message-ID": mid, "X-Agent-Report-Id": rid, "Auto-Submitted": "auto-generated"}
    attempts = (row["attempts"] if row else 0) or 0
    last = ""
    for i in range(IN_PROCESS_ATTEMPTS):
        if attempts >= MAX_TOTAL_ATTEMPTS and not force:
            break
        attempts += 1
        _set(store, rid, attempts=attempts)                     # persisted before SMTP
        store.log(rid, "report_attempted", f"attempt {attempts}")
        try:
            mailer.send(recipient, subject, text_body, [], html=html_body, headers=headers)
        except Exception as e:  # noqa: BLE001
            last = safe_error(e)
            store.log(rid, "report_failed", f"attempt {attempts}: {last}")
            _set(store, rid, last_error=last)
            if i < IN_PROCESS_ATTEMPTS - 1 and attempts < MAX_TOTAL_ATTEMPTS:
                sleep(BACKOFF_BASE_S * 2 ** i)
            continue
        _set(store, rid, status="sent", sent_at=datetime.now(UTC), last_error="", next_attempt_at=None)
        store.log(rid, "report_sent", f"attempt {attempts}")
        return Outcome("sent", "", attempts)

    if attempts >= MAX_TOTAL_ATTEMPTS and not force:
        _set(store, rid, status="failed", last_error=last)
        return Outcome("failed", last or "attempt budget spent", attempts)
    wait = min(RETRY_BASE_MIN * 2 ** max(0, attempts // IN_PROCESS_ATTEMPTS - 1), 240)
    _set(store, rid, status="retry", next_attempt_at=now + timedelta(minutes=wait), last_error=last)
    return Outcome("failed", f"{last}; next try in {wait} min", attempts)


def history(store, limit: int = 30) -> list[dict]:
    with store.engine.connect() as c:
        return [dict(r) for r in c.execute(select(report_deliveries).order_by(report_deliveries.c.report_date.desc()).limit(limit)).mappings()]
