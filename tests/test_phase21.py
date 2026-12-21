"""Regression tests for the Phase 2.1 audit findings (all offline, no network, no real mail)."""
import pytest
from typer.testing import CliRunner

from agent.eligibility import assess
from agent.errors import safe_error
from agent.models import content_key

P = "python react docker"


def ok(title, desc="", loc="Rabat, Maroc", **kw):
    return assess(title, desc, loc, "Acme", P, kw.get("source", "contacts"))


# --- eligibility false positives --------------------------------------------------------------
def test_internship_with_lead_or_responsable_in_title_is_not_senior():
    assert ok("Stage - Assistant Lead Developer Web", "Stage developpeur web Rabat").passed
    assert not ok("Senior Software Engineer Intern", "intern software Rabat").passed

def test_language_as_a_plus_is_not_required():
    r = ok("Software Intern", "Internship in Rabat. German is a plus. Required: English.")
    assert r.passed, r.reasons
    assert not ok("Software Intern", "Internship Rabat. Fluent German required.").passed

def test_years_range_uses_lower_bound():
    assert ok("Software Intern", "Internship Rabat. 1 to 3 years of experience.").passed
    assert not ok("Software Intern", "Internship Rabat. 5 years of experience required.").passed
    assert ok("Software Intern", "Internship Rabat. 3 years of experience is a plus.").passed

def test_neutral_sponsorship_sentence_is_manual_review_not_rejection():
    r = ok("Software Intern", "Internship, remote Morocco. We do not provide visa sponsorship.", "Remote")
    assert r.passed and any("verifier" in x for x in r.reasons)
    r2 = assess("Software Intern", "Internship in Berlin. No visa sponsorship.", "Berlin", "Acme", P, "greenhouse:x")
    assert not r2.passed

def test_stage_pfe_data_is_in_scope_for_family_but_pfe_class_rejected():
    r = assess("Stage PFA Data", "Stage PFA data en Rabat", "Rabat", "Acme", P, "contacts")
    assert r.passed and r.role_family in {"data", "ai_ml", "data_eng"}

# --- eligibility false negatives --------------------------------------------------------------
def test_early_stage_startup_is_not_an_internship():
    r = assess("Backend Developer", "We are an early-stage startup in Rabat. Python.", "Rabat", "Acme", P, "contacts")
    assert not r.passed and r.evidence  # evidence on every rejection

def test_sales_engineer_intern_rejected():
    assert not ok("Sales Engineer Intern", "internship Rabat python").passed

def test_english_word_sale_is_not_a_moroccan_city():
    r = assess("Software Intern", "Internship, on-site. Our sale team uses python. Sale, CA.", "London", "Acme", P, "greenhouse:x")
    assert not r.passed and r.location_tier != "morocco"


# --- vacancy identity --------------------------------------------------------------------------
def test_missing_company_never_merges_distinct_vacancies():
    a = content_key("", "Stage Developpeur", "Rabat", "rekrute", "111")
    b = content_key("", "Stage Developpeur", "Rabat", "rekrute", "222")
    assert a != b

def test_same_title_other_city_is_distinct_but_cross_board_duplicate_merges():
    assert content_key("Acme", "Dev Intern", "Paris") != content_key("Acme", "Dev Intern", "Berlin")
    assert content_key("Acme", "Dev Intern", "Rabat, Maroc", "a", "1") == content_key("ACME", "dev intern", "Rabat", "b", "9")


# --- error text --------------------------------------------------------------------------------
def test_safe_error_has_no_secrets():
    e = RuntimeError("connect postgresql://u:pass@db.host/x failed password=hunter2 mail me@x.com " + "A" * 40)
    t = safe_error(e)
    assert "pass@" not in t and "hunter2" not in t and "me@x.com" not in t and "AAAAAAAA" not in t

def test_safe_error_sqlalchemy_hides_statement():
    from sqlalchemy.exc import IntegrityError
    t = safe_error(IntegrityError("INSERT INTO applications VALUES (?)", {"draft": "letter text"}, ValueError("x")))
    assert "INSERT" not in t and "letter" not in t


# --- mock guard --------------------------------------------------------------------------------
def test_daily_refuses_mock_with_real_database(monkeypatch):
    from agent.cli import app
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@db.example/x")
    res = CliRunner().invoke(app, ["daily"])
    assert res.exit_code == 2

def test_daily_mock_allowed_on_sqlite(monkeypatch, tmp_path):
    from agent.cli import guard_mock
    from agent.config import get_settings
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/t.db")
    get_settings.cache_clear() if hasattr(get_settings, "cache_clear") else None
    guard_mock(get_settings())


# --- migrations --------------------------------------------------------------------------------
def test_migrate_is_noop_when_current_and_truthful(tmp_path):
    from agent.store import Store
    url = f"sqlite:///{tmp_path}/m.db"
    first = Store(url, auto_migrate=False).migrate()
    assert first  # fresh db applies versions
    assert Store(url, auto_migrate=False).migrate() == []

def test_failed_migration_does_not_record_version_and_raises(tmp_path, monkeypatch):
    from agent import store as S
    url = f"sqlite:///{tmp_path}/f.db"
    S.Store(url)
    bad = (99, "bad", [], ["THIS IS NOT SQL"])
    monkeypatch.setattr(S, "MIGRATIONS", S.MIGRATIONS + [bad])
    with pytest.raises(Exception):
        S.Store(url)
    st = S.Store.__new__(S.Store)
    from sqlalchemy import create_engine
    st.engine = create_engine(url)
    assert 99 not in st._versions()

def test_concurrent_migrators_sqlite(tmp_path):
    import threading
    from agent.store import Store
    url = f"sqlite:///{tmp_path}/c.db"
    errs = []
    def go():
        try:
            Store(url)
        except Exception as e:  # noqa: BLE001
            errs.append(e)
    ts = [threading.Thread(target=go) for _ in range(4)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert not errs, errs


# --- LLM fallback error clarity ----------------------------------------------------------------
def test_fallback_reports_status_per_provider_without_leaking():
    import httpx
    from agent.providers.llm import FallbackLLM, GeminiLLM, GroqLLM

    def handler(request):
        return httpx.Response(429 if "googleapis" in str(request.url) else 401, json={"error": "secret-body"})
    c = httpx.Client(transport=httpx.MockTransport(handler))
    llm = FallbackLLM(GeminiLLM("KEY123", client=c), GroqLLM("KEY456", client=c))
    with pytest.raises(RuntimeError) as e:
        llm.complete("s", "p")
    m = str(e.value)
    assert "gemini=HTTP 429" in m and "groq=HTTP 401" in m and "KEY" not in m and "secret-body" not in m
