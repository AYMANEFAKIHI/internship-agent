from agent.eligibility import assess

PROFILE = "Skills: Python, React, Docker, PostgreSQL, AWS"


def test_call_center_is_rejected():
    e = assess("Téléconseiller(ère) stage", "centre d'appel", "Rabat")
    assert not e.passed and "non technique" in e.reasons[0]


def test_pfa_python_in_rabat_passes_and_classifies():
    e = assess("Stage PFA Développeur Python", "Stage PFA de 2 mois à Rabat. Python, Docker, PostgreSQL.", "Rabat", profile=PROFILE)
    assert e.passed and e.pfa_class == "pfa_2027" and e.location_tier == "morocco"
    assert {"python", "docker", "postgresql"} <= set(e.skills_matched)


def test_pfe_is_out_of_scope():
    e = assess("Stage PFE Data Engineer", "Stage de fin d'études 6 mois", "Casablanca")
    assert not e.passed and e.pfa_class == "pfe"


def test_senior_and_experience_rejected():
    assert not assess("Senior Software Engineer Intern", "", "").passed
    e = assess("Software Engineer Intern", "We want 5 years of experience in Java", "Remote")
    assert not e.passed and "ans" in " ".join(e.reasons)


def test_visa_and_language_hard_checks():
    assert not assess("Software Engineer Intern", "Must be authorized to work in the US. No sponsorship.", "NYC").passed
    assert not assess("Backend Intern", "Fluent German required", "Berlin").passed


def test_not_internship_and_irrelevant():
    assert not assess("Backend Developer", "Python, 1 year", "Remote").passed
    assert not assess("Stage en marketing digital", "réseaux sociaux", "Rabat").passed


def test_requirements_split_with_evidence():
    d = "Requirements\n- Python and SQL\nNice to have\n- Docker experience"
    e = assess("Software Engineering Intern", d, "Remote")
    assert any("Python" in r for r in e.required) and any("Docker" in r for r in e.preferred)
    assert "preuve" in e.summary()


def test_pipeline_rejects_ineligible_without_llm_and_dedups_across_boards(tmp_path):
    from agent.config import Settings
    from agent.models import AppStatus, Job
    from agent.pipeline import run
    from agent.providers.mock import MockMail
    from agent.store import Store

    class Boom:
        calls = 0
        def complete(self, s, u):
            Boom.calls += 1
            return "90"

    class Src:
        def fetch(self):
            return [Job(source="rekrute", external_id="1", title="Téléconseiller stage", company="Acme", url="u"),
                    Job(source="a", external_id="2", title="Stage PFA Python", company="Acme", url="u2",
                        description="Stage PFA, Rabat, Python"),
                    Job(source="b", external_id="9", title="Stage PFA Python", company="ACME", url="u3",
                        description="Stage PFA, Rabat, Python")]
    st = {}
    out = run(Settings(), [Src()], Boom(), MockMail(), set(), "Python", None, 0, st)
    assert [a.status for a in out][0] == AppStatus.REJECTED and Boom.calls >= 1
    assert len(out) == 2 and st["ineligible"] == 1  # third is a cross-board duplicate
    s = Store(f"sqlite:///{tmp_path}/e.db")
    for a in out:
        s.save(a)
    saved = s.get("a:2")
    assert saved and "pfa_2027" in s.engine.connect().exec_driver_sql("select pfa_class from applications where dedup_key='a:2'").scalar()
    assert s.content_keys()


def test_onsite_abroad_without_remote_is_rejected_but_remote_ok():
    assert not assess("Software Engineer Intern", "Python", "London, UK", source="lever:x").passed
    assert assess("Software Engineer Intern", "Python, remote friendly", "London, UK", source="lever:x").passed
