import ast
import inspect
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage

import pytest
from agent import recruitment as R
from agent.models import AppStatus, Application, Job
from agent.store import Store


def raw(frm, subj, body, mid="<m1@x>", date="Mon, 14 Dec 2026 10:00:00 +0000"):
    m = EmailMessage()
    m["From"], m["To"], m["Subject"], m["Message-ID"], m["Date"] = frm, "me@gmail.com", subj, mid, date
    m.set_content(body)
    return m.as_bytes()


def msg(frm, subj, body, mid="<m1@x>"):
    return R.parse_message(raw(frm, subj, body, mid))


@pytest.mark.parametrize("subj,body,cat", [
    ("Re: Candidature", "Malheureusement nous n'avons pas retenu votre candidature.", "rejection"),
    ("Entretien", "Nous aimerions vous inviter à un entretien. Quelles sont vos disponibilités ?", "interview"),
    ("Votre dossier", "Merci de nous fournir votre convention de stage signée.", "document_request"),
    ("Re: stage", "Votre profil nous intéresse, nous revenons vers vous.", "positive"),
    ("Accusé de réception", "Nous avons bien reçu votre candidature.", "auto_ack"),
    ("Hello", "Bonne journée", "unknown"),
])
def test_classification(subj, body, cat):
    c, ev = R.classify(msg("rh@acme.ma", subj, body))
    assert c == cat
    assert (ev != "") == (cat != "unknown")


def test_rejection_beats_polite_positive_words():
    assert R.classify(msg("a@b.ma", "Re", "Thank you. Unfortunately we are not moving forward with your application."))[0] == "rejection"


APPS = [dict(dedup_key="contacts:1", company="ACME TECH", title="Candidature", contact_email="rh@acme.ma", source="contacts"),
        dict(dedup_key="contacts:2", company="OTHER", title="x", contact_email="hr@other.com", source="contacts")]


def test_matching_rules():
    assert R.match_application(msg("rh@acme.ma", "s", "b"), APPS)[0] == "contacts:1"
    assert R.match_application(msg("jean@acme.ma", "s", "b"), APPS)[0] == "contacts:1"      # same domain
    assert R.match_application(msg("x@random.com", "re", "hello"), APPS)[0] is None          # no evidence
    assert R.match_application(msg("x@gmail.com", "ACME TECH", "b"), APPS)[0] is None        # 1 point is not enough


def mk_store(tmp_path):
    st = Store(f"sqlite:///{tmp_path}/r.db")
    a = Application(job=Job(source="contacts", external_id="1", title="Candidature", company="ACME TECH", url="u",
                            contact_email="rh@acme.ma"), status=AppStatus.SENT, draft="x")
    st.save(a)
    return st


def test_sync_idempotent_and_updates_conversation(tmp_path):
    st = mk_store(tmp_path)
    ms = [msg("rh@acme.ma", "Entretien", "Pouvons-nous planifier un entretien ?", "<a@x>")]
    s1 = R.sync(st, ms)
    s2 = R.sync(st, ms)  # duplicate message ids are ignored
    assert s1["new"] == 1 and s1["matched"] == 1 and s2["new"] == 0
    with st.engine.connect() as c:
        assert c.exec_driver_sql("select conversation_status from applications").scalar() == "interview"
        assert c.exec_driver_sql("select count(*) from emails").scalar() == 1
        assert c.exec_driver_sql("select count(*) from events where event='email_classified'").scalar() == 1
        assert "BROUILLON" in c.exec_driver_sql("select suggested_reply from emails").scalar()


def test_ack_does_not_downgrade_interview(tmp_path):
    st = mk_store(tmp_path)
    R.sync(st, [msg("rh@acme.ma", "Entretien", "entretien demain", "<1@x>")])
    R.sync(st, [msg("rh@acme.ma", "Accusé de réception", "Nous avons bien reçu votre candidature", "<2@x>")])
    with st.engine.connect() as c:
        assert c.exec_driver_sql("select conversation_status from applications").scalar() == "interview"


def test_followups_no_duplicates_and_stop_on_reply(tmp_path):
    st = mk_store(tmp_path)
    st.log("contacts:1", "sent", "rh@acme.ma")
    now = datetime.now(UTC)
    assert R.schedule_followups(st, now) == []                       # not due yet
    due = R.schedule_followups(st, now + timedelta(days=8))
    assert len(due) == 1 and due[0]["stage"] == 1
    R.schedule_followups(st, now + timedelta(days=8))                # run twice: still one scheduled event
    with st.engine.connect() as c:
        assert c.exec_driver_sql("select count(*) from events where event='followup_scheduled_1'").scalar() == 1
    st.log("contacts:1", "followup_done", "manual")
    assert R.schedule_followups(st, now + timedelta(days=8)) == []   # stage 2 is 14 days later
    assert len(R.schedule_followups(st, now + timedelta(days=30))) == 1
    st.log("contacts:1", "followup_done", "manual")
    assert R.schedule_followups(st, now + timedelta(days=90)) == []  # max two follow-ups


def test_reply_cancels_followup(tmp_path):
    st = mk_store(tmp_path)
    st.log("contacts:1", "sent", "x")
    R.sync(st, [msg("rh@acme.ma", "Re", "Merci", "<z@x>")])
    assert R.schedule_followups(st, datetime.now(UTC) + timedelta(days=60)) == []


def test_module_cannot_send_and_mailbox_is_readonly():
    src = inspect.getsource(R)
    imports = {n.names[0].name for n in ast.walk(ast.parse(src)) if isinstance(n, (ast.Import, ast.ImportFrom))}
    assert "smtplib" not in imports and "agent.providers.smtp" not in imports
    assert "readonly=True" in src and "BODY.PEEK" in src and ".store(" not in src and ".copy(" not in src


def test_fetch_uses_readonly_peek():
    class Box:
        calls = []
        def select(self, box, readonly=False): self.calls.append(("select", readonly)); return "OK", [b"1"]
        def search(self, *a): return "OK", [b"1"]
        def fetch(self, uid, what): self.calls.append(("fetch", what)); return "OK", [(b"1", raw("rh@acme.ma", "s", "b"))]
    b = Box()
    out = R.fetch_recent("me@gmail.com", "x", 5, client=b)
    assert ("select", True) in b.calls and ("fetch", "(BODY.PEEK[])") in b.calls and len(out) == 1
