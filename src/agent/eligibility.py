"""Deterministic, evidence-based eligibility. Runs BEFORE the LLM: hard failures cost zero quota.

Every verdict carries `evidence`: short quotes from the offer that justify it."""
import re
from dataclasses import dataclass, field

ROLE_FAMILIES = {
    "ai_ml": r"\b(machine learning|deep learning|\bml\b|\bai\b|intelligence artificielle|nlp|computer vision|llm|data scien\w+)\b",
    "data_eng": r"\b(data engineer\w*|big data|etl|data pipeline\w*|analytics engineer|bi developer|power ?bi)\b",
    "cloud_devops": r"\b(devops|cloud|sre|site reliability|kubernetes|docker|aws|azure|gcp|infrastructure|syst[eè]mes? et r[ée]seaux)\b",
    "fullstack": r"\b(full[- ]?stack)\b",
    "backend": r"\b(back[- ]?end|backend|api|java|python|node\.?js|\.net|c#|django|spring)\b",
    "frontend": r"\b(front[- ]?end|frontend|react|angular|vue|next\.?js|web developer|d[ée]veloppeur web)\b",
    "swe": r"\b(software|d[ée]veloppeu\w+|developer|engineer|ing[ée]nieur (logiciel|informatique|d[ée]veloppement)|programmeur|mobile|android)\b",
    "research": r"\b(research|recherche|r&d|phd)\b",
}
# Roles that are not software internships (call centres, sales, support, telemarketing, ...).
NON_TECH = (r"t[ée]l[ée]conseill\w*|centre d'appel|call[- ]?cent\w*|t[ée]l[ée]marketing|t[ée]l[ée]prospect\w*|"
            r"service client|customer (service|support|care)|conseiller (client|commercial)|charg[ée]e? de client[èe]le|"
            r"agent (commercial|de saisie)|assistant(e)? (commercial|administratif|de direction)|vendeu\w*|"
            r"commercial(e)?\b|comptab\w*|chauffeur|magasinier|caissi\w*|serveu\w*|\bsupport (level|n1)|helpdesk")
INTERN = r"\b(stage|stagiaire|intern(ship)?|pfa|pfe|trainee|werkstudent|working student|praktikum|alternance|apprenti\w*)\b"
SENIOR = r"\b(senior|sr\.?|lead|principal|staff|manager|head of|directeur|responsable|architect|expert|confirm[ée]|exp[ée]riment[ée])\b"
YEARS = r"(\d{1,2})\s*\+?\s*(?:ans?|years?|yrs?)\b[^.\n]{0,40}(?:exp[ée]rience|experience|d'exp)|(?:exp[ée]rience|experience)[^.\n]{0,40}?(\d{1,2})\s*\+?\s*(?:ans?|years?)"
NEEDS_AUTH = (r"(must|need to|required to)[^.\n]{0,30}(authori[sz]ed|eligible|right) to work|work authori[sz]ation|"
              r"no (visa )?sponsorship|(without|not) (require|provide)[^.\n]{0,15}sponsorship|us citizen|security clearance|"
              r"green card|eligible to work in the (us|uk|eu)|permis de travail (requis|obligatoire)")
LANG_BLOCK = (r"(fluent|native|proficien\w*|business[- ]level|c1|c2|required|must)[^.\n]{0,25}\b(german|deutsch|dutch|japanese|"
              r"mandarin|korean|italian|spanish|portuguese|polish|swedish)\b|\b(german|deutsch|dutch|japanese)[^.\n]{0,20}(fluent|native|required|mandatory)")
MOROCCO = r"\b(maroc|morocco|rabat|casablanca|casa\b|kenitra|k[ée]nitra|sal[ée]|t[ée]mara|tanger|marrakech|fes|f[èe]s|agadir)\b"
REMOTE = r"\b(remote|t[ée]l[ée]travail|worldwide|anywhere|work from home)\b"
OPEN_WORLD = r"(emea|europe|worldwide|anywhere|global|open to (candidates|applicants) (worldwide|from))"
DURATION = r"(\d{1,2})\s*(?:-|à|to)?\s*(\d{1,2})?\s*(mois|months?)"


@dataclass
class Eligibility:
    passed: bool = True
    reasons: list[str] = field(default_factory=list)     # why it failed (hard rules)
    evidence: list[str] = field(default_factory=list)    # quotes supporting every statement
    role_family: str = "other"
    pfa_class: str = "unknown"      # pfa_2027 | pfe | stage_other | not_internship
    location_tier: str = "other"    # morocco | remote | international_open | other
    required: list[str] = field(default_factory=list)
    preferred: list[str] = field(default_factory=list)
    skills_matched: list[str] = field(default_factory=list)

    def summary(self) -> str:
        head = "OK" if self.passed else "REJET: " + "; ".join(self.reasons)
        lines = [head, f"famille={self.role_family} type={self.pfa_class} lieu={self.location_tier}"]
        if self.skills_matched:
            lines.append("competences en commun: " + ", ".join(self.skills_matched))
        if self.required:
            lines.append("requis: " + " | ".join(self.required[:6]))
        if self.preferred:
            lines.append("souhaite: " + " | ".join(self.preferred[:6]))
        lines += [f'preuve: "{e}"' for e in self.evidence[:6]]
        return "\n".join(lines)


def _quote(text: str, m: re.Match, w: int = 50) -> str:
    return re.sub(r"\s+", " ", text[max(0, m.start() - w): m.end() + w]).strip()[:140]


def _sections(desc: str) -> tuple[list[str], list[str]]:
    """Split bullet-like lines into required vs preferred using the headings found in the text."""
    req, pref, mode = [], [], None
    for raw in re.split(r"[\n\r•·▪\-–]+|<li>|</li>|<br\s*/?>", desc):
        line = re.sub(r"<[^>]+>", "", raw).strip()
        if not line:
            continue
        low = line.lower()
        if re.search(r"nice to have|preferred|bonus|plus\b|souhait\w*|appr[ée]ci\w*|atout", low) and len(line) < 60:
            mode = "pref"; continue
        if re.search(r"requirements?|qualifications?|must have|you have|profil|comp[ée]tences|exig\w*|requis", low) and len(line) < 60:
            mode = "req"; continue
        if mode and 8 < len(line) < 200:
            (pref if mode == "pref" else req).append(line)
    return req, pref


def profile_skills(profile: str) -> list[str]:
    known = ["python", "java", "javascript", "typescript", "react", "next.js", "node.js", "c#", ".net", "sql", "postgresql",
             "mongodb", "docker", "aws", "linux", "git", "ci/cd", "rag", "kubernetes", "flask", "django", "fastapi", "tailwind",
             "android", "oracle", "redis", "graphql", "rest", "azure", "machine learning", "nlp"]
    low = profile.lower()
    return [k for k in known if k in low]


def assess(title: str, description: str = "", location: str = "", company: str = "", profile: str = "",
           source: str = "") -> Eligibility:
    e = Eligibility()
    title_l = title.lower()
    text = f"{title}\n{description}"
    blob = f"{text}\n{location}"

    m = re.search(NON_TECH, title, re.I)
    if m:
        e.passed = False
        e.reasons.append("poste non technique (centre d'appel / commercial / support)")
        e.evidence.append(_quote(title, m))
        e.pfa_class = "not_internship"
        return e

    for fam, rx in ROLE_FAMILIES.items():
        if re.search(rx, text, re.I):
            e.role_family = fam
            break
    if e.role_family == "other":
        e.passed = False
        e.reasons.append("aucun lien avec le logiciel / data / cloud")
        e.evidence.append(title[:100])
        return e

    # internship type and PFA 2027 classification
    mi = re.search(INTERN, blob, re.I)
    if re.search(r"\bpfa\b|projet de fin d'ann[ée]e|stage (d')?initiation|stage (de )?(4|quatri[èe]me)|stage ing[ée]nieur 4", blob, re.I):
        e.pfa_class = "pfa_2027"
        e.evidence.append(_quote(blob, re.search(r"\bpfa\b|projet de fin d'ann[ée]e|stage (d')?initiation|stage (de )?(4|quatri[èe]me)|stage ing[ée]nieur 4", blob, re.I)))
    elif re.search(r"\bpfe\b|fin d'[ée]tudes?|graduation project|master'?s thesis|6 mois|6 months", blob, re.I):
        e.pfa_class = "pfe"
        e.evidence.append(_quote(blob, re.search(r"\bpfe\b|fin d'[ée]tudes?|graduation project|master'?s thesis|6 mois|6 months", blob, re.I)))
    elif mi:
        e.pfa_class = "stage_other"
        e.evidence.append(_quote(blob, mi))
    else:
        e.pfa_class = "not_internship"
    if e.pfa_class == "not_internship":
        e.passed = False
        e.reasons.append("ce n'est pas un stage")
    if e.pfa_class == "pfe":
        e.passed = False
        e.reasons.append("stage de fin d'etudes (PFE) : hors cible PFA 2027")

    ms = re.search(SENIOR, title, re.I)
    if ms:
        e.passed = False
        e.reasons.append("niveau senior/management")
        e.evidence.append(_quote(title, ms))
    for m in re.finditer(YEARS, description, re.I):
        n = int(next(g for g in m.groups() if g))
        if n >= 3:
            e.passed = False
            e.reasons.append(f"{n}+ ans d'experience exiges")
            e.evidence.append(_quote(description, m))
            break

    mv = re.search(NEEDS_AUTH, blob, re.I)
    if mv:
        e.passed = False
        e.reasons.append("autorisation de travail / visa non compatible")
        e.evidence.append(_quote(blob, mv))
    ml = re.search(LANG_BLOCK, blob, re.I)
    if ml:
        e.passed = False
        e.reasons.append("langue exigee que le profil n'a pas (FR/EN/AR seulement)")
        e.evidence.append(_quote(blob, ml))

    md = re.search(DURATION, blob, re.I)
    if md and e.pfa_class == "pfa_2027":
        hi = int(md.group(2) or md.group(1))
        if hi > 4:
            e.reasons.append(f"duree {hi} mois : longue pour un PFA (a verifier)")
            e.evidence.append(_quote(blob, md))

    if re.search(MOROCCO, blob, re.I):
        e.location_tier = "morocco"
    elif re.search(REMOTE, blob, re.I):
        e.location_tier = "remote"
    elif re.search(OPEN_WORLD, blob, re.I):
        e.location_tier = "international_open"
    else:
        e.location_tier = "other"
    if e.location_tier == "other" and source.startswith(("greenhouse", "lever")) and not mv:
        # on-site abroad with no remote/open-location statement: not reachable from Morocco, no evidence it accepts us
        e.passed = False
        e.reasons.append("poste sur site hors Maroc sans mention de teletravail ni d'ouverture internationale")
        e.evidence.append(f"lieu: {location or 'non precise'}")

    e.required, e.preferred = _sections(description)
    low = text.lower()
    e.skills_matched = [k for k in profile_skills(profile) if re.search(rf"(?<![\w]){re.escape(k)}(?![\w])", low)]
    return e
