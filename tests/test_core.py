import pytest
from agent.config import Settings
from agent.models import AppStatus, Application, Job
from agent.pipeline import run
from agent.providers.mock import MockJobSource, MockLLM, MockMail


def test_illegal_transition():
    a = Application(job=Job(source="s", external_id="1", title="t", company="c", url="u"))
    with pytest.raises(ValueError):
        a.move(AppStatus.SENT)


def test_dedup_and_no_send():
    mail, seen = MockMail(), set()
    first = run(Settings(), [MockJobSource()], MockLLM(), mail, seen)
    second = run(Settings(), [MockJobSource()], MockLLM(), mail, seen)
    assert len(first) == 1 and second == []
    assert mail.sent == []
    assert first[0].status == AppStatus.PENDING_APPROVAL


def test_low_score_rejected_and_docx(tmp_path):
    from agent.drafting import write_docx
    class Low(MockLLM):
        def complete(self, system, prompt):
            return "10"
    out = run(Settings(), [MockJobSource()], Low(), MockMail(), set())
    assert out[0].status == AppStatus.REJECTED and out[0].draft == ""
    assert write_docx("a\n\nb", tmp_path / "x.docx").exists()


def test_normalize_url_handles_at_in_password():
    from agent.store import normalize_url
    u = normalize_url("postgresql://postgres:p@ss:w/rd@db.example.co:5432/postgres")
    assert u == "postgresql+psycopg://postgres:p%40ss%3Aw%2Frd@db.example.co:5432/postgres"
    assert normalize_url("sqlite:///x.db") == "sqlite:///x.db"


def test_proofread_keeps_original_on_bad_reply():
    from agent.drafting import proofread
    class Short(MockLLM):
        def complete(self, s, p): return "x"
    assert proofread(Short(), "a long original email text here") == "a long original email text here"
