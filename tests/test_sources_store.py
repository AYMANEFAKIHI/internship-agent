import httpx
from agent.providers.llm import parse_score
from agent.providers.sources import GreenhouseSource, LeverSource, RemotiveSource
from agent.store import Store
from agent.models import AppStatus, Application, Job, Score


def client(payload):
    return httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=payload)))


def test_greenhouse_filters_keywords():
    c = client({"jobs": [{"id": 1, "title": "Software Intern", "absolute_url": "u", "location": {"name": "X"}, "content": "d"},
                         {"id": 2, "title": "Staff Engineer", "absolute_url": "u2"}]})
    jobs = GreenhouseSource(["acme"], ["intern"], c).fetch()
    assert [j.external_id for j in jobs] == ["1"]


def test_lever_and_remotive():
    assert len(LeverSource(["a"], ["stage"], client([{"id": "x", "text": "Stage data", "hostedUrl": "u"}])).fetch()) == 1
    assert len(RemotiveSource(["data"], ["intern"], client({"jobs": [{"id": 5, "title": "Data Intern", "company_name": "C", "url": "u"}]})).fetch()) == 1


def test_parse_score():
    assert parse_score("Score: 82/100") == 82 and parse_score("n/a") == 0 and parse_score("250") == 100


def test_store_roundtrip(tmp_path):
    st = Store(f"sqlite:///{tmp_path}/t.db")
    a = Application(job=Job(source="s", external_id="1", title="t", company="c", url="u"), status=AppStatus.PENDING_APPROVAL, score=Score(value=70))
    st.save(a); st.save(a)
    assert st.seen_keys() == {"s:1"} and len(st.pending()) == 1


def test_keyword_word_boundary():
    from agent.providers.sources import _match
    assert _match("Research Intern (PhD)", ["intern"]) and _match("Stage data", ["stage"])
    assert not _match("Manager, Internal Product Analytics", ["intern"])
