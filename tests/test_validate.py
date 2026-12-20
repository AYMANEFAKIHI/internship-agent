from agent.models import Job
from agent.validate import check_document

PROFILE = "Developer (PFA), 2026. +30% efficiency. Python, React."
GOOD_FR = ("Madame, Monsieur,\n\nEtudiant en 4e annee d'ingenierie informatique a l'EMSI Rabat, je vous adresse ma candidature pour un stage PFA "
           "au sein de Acme. J'ai realise une plateforme avec Python et React lors d'un stage PFA en 2026 et j'ai ameliore l'efficacite de "
           "+30% dans un projet de classes preparatoires. Je souhaite mettre ces competences au service de vos equipes pour contribuer a "
           "vos projets numeriques et apprendre aupres de vos ingenieurs. Mon CV est ci-joint, et je reste disponible pour un entretien "
           "dans les locaux de Acme a Rabat ou a distance, selon vos preferences, avec plaisir et sans delai particulier pour moi. "
           "Je vous remercie par avance pour votre attention et vous prie d'agreer mes salutations distinguees.\n\nAymane Fakihi")
JOB = Job(source="contacts", external_id="1", title="Candidature", company="Acme", url="u", contact_email="rh@acme.ma")


def test_good_letter_passes(tmp_path):
    cv = tmp_path / "cv.pdf"; cv.write_bytes(b"0" * 6000)
    assert check_document(GOOD_FR, JOB, PROFILE, [str(cv)]).ok


def test_pfe_company_truncation_placeholder_and_attachment():
    bad = GOOD_FR.replace("stage PFA", "stage PFE", 1).replace("Acme", "Autre")
    r = check_document(bad, JOB, PROFILE, [])
    msgs = " ".join(r.errors)
    assert "PFE" in msgs and "entreprise" in msgs and "CV joint" in msgs
    assert not check_document(GOOD_FR[:-60] + " et je vous", JOB, PROFILE, ["x"]).ok
    assert any("placeholder" in e for e in check_document(GOOD_FR + "\n[Nom du recruteur]", JOB, PROFILE).errors)


def test_invented_claims_and_numbers():
    r = check_document(GOOD_FR.replace("+30%", "+80%") + " Ingenieur diplome avec 5 ans d'experience.", JOB, PROFILE, [])
    assert any("80%" in e for e in r.errors) and any("diplom" in e.lower() or "ans" in e for e in r.errors)


def test_language_and_recipient():
    en = Job(source="greenhouse:x", external_id="1", title="Backend Intern", company="Acme", url="u", contact_email="no-reply@acme.com")
    r = check_document(GOOD_FR, en, PROFILE, [])
    assert any("langue" in e for e in r.errors) and any("no-reply" in e for e in r.errors)


def test_empty_is_rejected():
    assert not check_document("", JOB).ok


def test_send_blocks_invalid_letter(tmp_path):
    from agent.config import Settings
    from agent.models import AppStatus, Application
    from agent.providers.mock import MockMail
    from agent.sender import send_approved
    from agent.store import Store
    st = Store(f"sqlite:///{tmp_path}/v.db")
    a = Application(job=JOB, status=AppStatus.APPROVED, draft="trop court")
    st.save(a)
    mail = MockMail()
    out = send_approved(st, Settings(dry_run=False), mail)
    assert "blocked" in out[0] and not getattr(mail, "sent", [])
    assert st.get(JOB.dedup_key).status == AppStatus.APPROVED


def test_mock_draft_75_is_blocked():
    assert not check_document("75", JOB, PROFILE, []).ok


def test_company_token_match_ignores_legal_suffix():
    j = Job(source="contacts", external_id="2", title="c", company="MEDITEL MAROC SARL", url="u")
    assert not any("entreprise" in e for e in check_document(GOOD_FR.replace("Acme", "Meditel"), j, PROFILE, []).errors)


def test_prepare_never_sends_and_reports_gates(tmp_path, monkeypatch):
    from typer.testing import CliRunner
    from agent.cli import app
    from agent.models import AppStatus, Application, Score
    from agent.providers.mock import LETTER
    from agent.store import Store
    db = f"sqlite:///{tmp_path}/p.db"
    monkeypatch.setenv("DATABASE_URL", db)
    st = Store(db)
    st.save(Application(job=Job(source="lever:x", external_id="1", title="Backend Intern", company="Acme", url="https://x",
                                contact_email="jobs@acme.com"), status=AppStatus.PENDING_APPROVAL, score=Score(value=85), draft=LETTER))
    out = CliRunner().invoke(app, ["prepare", "lever:x:1"])
    assert out.exit_code == 0 and "Rien n'est envoye" in out.output
    assert "[x] lettre validee" in out.output and "[x] score >= 80" in out.output
    assert st.get("lever:x:1").status == AppStatus.PENDING_APPROVAL
