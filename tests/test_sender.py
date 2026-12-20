from agent.config import Settings
from agent.models import AppStatus, Application, Job, Score
from agent.providers.mock import LETTER
from agent.sender import send_approved
from agent.store import Store


class Flaky:
    def __init__(self): self.calls = 0
    def send(self, to, subject, body, att):
        self.calls += 1
        if self.calls == 1:
            raise OSError("smtp down")


def mk(st, n, email="hr@x.com"):
    a = Application(job=Job(source="s", external_id=str(n), title="t", company="Acme", url="u", contact_email=email),
                    status=AppStatus.APPROVED, score=Score(value=80), draft=LETTER)
    st.save(a)


def test_retry_never_duplicates(tmp_path):
    st, mail = Store(f"sqlite:///{tmp_path}/a.db"), Flaky()
    s = Settings(dry_run=False)
    mk(st, 1)
    send_approved(st, s, mail)           # fails -> FAILED
    assert st.get("s:1").status == AppStatus.FAILED
    a = st.get("s:1"); a.move(AppStatus.APPROVED); st.save(a)   # human re-approves
    send_approved(st, s, mail)           # succeeds
    send_approved(st, s, mail)           # nothing left to send
    assert mail.calls == 2 and st.get("s:1").status == AppStatus.SENT


def test_dry_run_and_cap(tmp_path):
    st = Store(f"sqlite:///{tmp_path}/b.db")
    for i in range(3): mk(st, i)
    mail = Flaky(); mail.calls = 1
    assert all("dry-run" in l for l in send_approved(st, Settings(dry_run=True), mail))
    assert mail.calls == 1 and all(st.get(f"s:{i}").status == AppStatus.APPROVED for i in range(3))
    out = send_approved(st, Settings(dry_run=False, max_applications_per_day=2), mail)
    assert sum(l.startswith("sent") for l in out) == 2 and "cap" in out[-1]


def test_cv_attached_by_language(tmp_path):
    from agent.sender import cv_for
    fr, en = tmp_path / "fr.pdf", tmp_path / "en.pdf"
    fr.write_bytes(b"x"); en.write_bytes(b"x")
    s = Settings(cv_fr_path=str(fr), cv_en_path=str(en))
    mk_job = lambda src: Job(source=src, external_id="1", title="t", company="c", url="u")
    assert cv_for(mk_job("contacts"), s) == [str(fr)] and cv_for(mk_job("lever:x"), s) == [str(en)]
    assert cv_for(mk_job("contacts"), Settings(cv_fr_path="/nope")) == []
