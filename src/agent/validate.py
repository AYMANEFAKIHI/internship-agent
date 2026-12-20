"""Document validation: an application cannot become PENDING_APPROVAL / be sent with a failing letter."""
import re
from dataclasses import dataclass, field
from pathlib import Path

from agent.models import Job

FREE_NOREPLY = r"(no[-_.]?reply|donotreply|do[-_.]not[-_.]reply|mailer-daemon)@"
EMAIL_RX = r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$"
FR_WORDS = {"je", "vous", "pour", "dans", "avec", "une", "des", "les", "est", "stage", "candidature", "madame", "monsieur"}
EN_WORDS = {"i", "you", "for", "with", "the", "and", "internship", "application", "dear", "am", "my"}
# claims that the public CV does not support
INVENTED = [r"\bdipl[ôo]m[ée]e?\b", r"\bmaster\b", r"\bphd\b|\bdoctorat\b", r"\b(\d{1,2})\s*(ans|years?)\s*d['e ]\s*(exp[ée]rience|experience)",
            r"\bing[ée]nieur (dipl[ôo]m[ée]|d'[ée]tat)\b", r"\bgoogle\b.*\bstage\b|\bstage\b.*\bgoogle\b",
            r"\bcertifi[ée]e? (aws )?(solutions architect|professional)\b"]


@dataclass
class Result:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors

    def summary(self) -> str:
        if self.ok and not self.warnings:
            return "OK"
        return ("OK" if self.ok else "A CORRIGER") + "".join(f"\n- ERREUR: {e}" for e in self.errors) + \
            "".join(f"\n- avertissement: {w}" for w in self.warnings)


def _lang_ok(text: str, expected: str) -> bool:
    words = re.findall(r"[a-zàâçéèêëîïôûùüÿœ']+", text.lower())
    fr, en = sum(w in FR_WORDS for w in words), sum(w in EN_WORDS for w in words)
    return fr > en if expected == "fr" else en > fr


def expected_language(job: Job) -> str:
    return "fr" if job.source in {"contacts", "rekrute", "emploi.ma"} else "en"


def check_document(draft: str, job: Job, profile: str = "", cv_paths: list[str] | None = None,
                   is_pfe_offer: bool = False, check_recipient: bool = True) -> Result:
    r = Result()
    d = (draft or "").strip()
    if len(d) < 500:
        r.errors.append("lettre trop courte ou vide")
    if len(d) > 3800:
        r.warnings.append("lettre longue (> 3800 caracteres)")
    # truncation
    if d and not re.search(r"[.!?»\)]\s*$", d.splitlines()[-1].strip()) and len(d.splitlines()[-1].split()) > 4:
        r.errors.append("la lettre semble tronquee (derniere ligne sans ponctuation finale)")
    if re.search(r"(\.\.\.|…)\s*$", d):
        r.errors.append("la lettre se termine par des points de suspension")
    if re.search(r"\[[^\]]{1,40}\]|\{\{|<[A-Za-z /]+>|\bXXX\b|lorem ipsum|\bTODO\b", d):
        r.errors.append("placeholder non remplace dans la lettre")
    if re.search(r"\b(\w{3,})\s+\1\b", d, re.I):
        r.warnings.append("mot repete (ex. 'de de')")
    # PFA vs PFE
    if re.search(r"\bPFE\b|fin d'[ée]tudes", d, re.I) and not is_pfe_offer:
        r.errors.append("mentionne PFE / fin d'etudes alors que la cible est un stage PFA")
    if job.source == "contacts" and not re.search(r"\bPFA\b", d):
        r.errors.append("candidature spontanee sans mention du stage PFA")
    # company / title
    company = re.sub(r"\s+", " ", job.company or "").strip()
    if company and len(company) > 2 and company.lower() not in d.lower():
        generic = {"maroc", "morocco", "sarl", "group", "groupe", "societe", "société", "services", "international", "technologies",
                   "technology", "consulting", "systems", "industriel", "industrielle", "nationale", "des", "du", "de", "et"}
        toks = [t for t in re.findall(r"[a-zA-Z0-9&]+", company.lower()) if len(t) >= 3 and t not in generic] or \
               re.findall(r"[a-zA-Z0-9&]+", company.lower())
        if not any(t in d.lower() for t in toks):
            r.errors.append(f"nom de l'entreprise ({company}) absent de la lettre")
    if job.source != "contacts" and job.title:
        key = re.sub(r"\(.*?\)|\s[-–|].*", "", job.title).strip().lower()
        if key and key not in d.lower() and not any(w in d.lower() for w in key.split()[:3] if len(w) > 4):
            r.warnings.append("intitule du poste non repris dans la lettre")
    # language
    lang = expected_language(job)
    if d and not _lang_ok(d, lang):
        r.errors.append(f"langue inattendue (attendu: {'francais' if lang == 'fr' else 'anglais'})")
    # invented claims
    for rx in INVENTED:
        m = re.search(rx, d, re.I)
        if m and not re.search(rx, profile, re.I):
            r.errors.append(f"affirmation non presente dans le profil: \"{m.group(0)[:40]}\"")
    for m in re.finditer(r"(\d{1,3})\s?%", d):
        if m.group(0).replace(" ", "") not in profile.replace(" ", ""):
            r.errors.append(f"chiffre non present dans le profil: {m.group(0)}")
    # attachments
    says_attached = re.search(r"ci[- ]joint|en pi[èe]ce jointe|attached|enclosed|joint(e)? (à|a) ce", d, re.I)
    existing = [p for p in (cv_paths or []) if Path(p).is_file()]
    if says_attached and not existing:
        r.errors.append("la lettre annonce un CV joint mais aucun fichier CV n'existe")
    if existing and any(Path(p).stat().st_size < 5_000 for p in existing):
        r.errors.append("fichier CV suspect (trop petit)")
    # recipient
    if check_recipient and job.contact_email:
        if not re.match(EMAIL_RX, job.contact_email) or re.search(FREE_NOREPLY, job.contact_email, re.I):
            r.errors.append("adresse destinataire invalide ou no-reply")
    return r
