import httpx
import pytest
from agent import health
from agent.config import Settings
from agent.models import Job
from agent.pipeline import run
from agent.providers.mock import MockLLM, MockMail
from agent.providers.sources import GreenhouseSource
from agent.store import Store


class OneJob:
    def fetch(self):
        return [Job(source="t", external_id="1", title="Stage PFA Développeur", company="X", url="u", description="d")]


class DeadLLM:
    def complete(self, system, user):
        raise httpx.HTTPError("quota")


def test_llm_outage_is_failed_not_ok():
    st = {}
    run(Settings(), [OneJob()], DeadLLM(), MockMail(), set(), "", None, 0, st)
    assert st["llm_errors"] == 1 and st["scored"] == 0
    assert health.evaluate(st)[0] == health.FAILED


def test_healthy_run_is_ok():
    st = {}
    run(Settings(), [OneJob()], MockLLM(), MockMail(), set(), "", None, 0, st)
    assert st["scored"] == 1
    assert health.evaluate(st)[0] == health.OK


def test_source_failures_counted():
    def boom(req):
        raise httpx.ConnectError("down")
    src = GreenhouseSource(["a", "b"], [], client=httpx.Client(transport=httpx.MockTransport(boom)))
    assert src.fetch() == []
    assert (src.attempts, src.errors) == (2, 2)
    assert health.evaluate(health.source_stats([src]))[0] == health.FAILED


def test_unknown_board_404_is_not_an_error():
    src = GreenhouseSource(["a"], [], client=httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(404))))
    src.fetch()
    assert src.errors == 0


def test_migrations_idempotent_and_run_records(tmp_path):
    s = Store(f"sqlite:///{tmp_path}/a.db")
    assert s.migrate() == []  # already applied by constructor
    rid = s.start_run()
    assert s.last_runs(1)[0]["status"] == "running"  # a crashed run never looks ok
    s.finish_run(rid, "failed", {"x": 1}, "boom")
    assert s.last_runs(1)[0]["status"] == "failed"


def test_set_fields_rejects_unknown_column(tmp_path):
    s = Store(f"sqlite:///{tmp_path}/b.db")
    with pytest.raises(ValueError):
        s.set_fields("k", status="approved")
