from pathlib import Path
from docx import Document
from agent.models import Job

SYSTEM = ("You write concise, honest cover letters for internship applications. Use ONLY facts present in the "
          "candidate profile; never invent experience. 150-200 words, professional, specific to the role.")


PROOF = ("Proofread this email. Fix only spelling, grammar and truncated words; keep the meaning, the facts and the "
         "length. Return the corrected email only, with no comment.")


def proofread(llm, text: str) -> str:
    try:
        out = llm.complete(PROOF, text).strip()
        return out if len(out) > 0.6 * len(text) else text  # ignore an obviously truncated reply
    except Exception:  # noqa: BLE001
        return text


def draft_letter(llm, profile: str, job: Job) -> str:
    return proofread(llm, llm.complete(SYSTEM, f"PROFILE:\n{profile}\n\nJOB: {job.title} at {job.company}\n{job.description[:3000]}"))


def write_docx(text: str, path: str | Path) -> Path:
    doc = Document()
    for para in text.split("\n\n"):
        doc.add_paragraph(para.strip())
    doc.save(str(path))
    return Path(path)


SPONTANEOUS = ("Write a short spontaneous internship application email in French (110-150 words), polite and specific. "
               "Use ONLY facts from the candidate profile. Say nothing about the company except its name and city; never "
               "invent what it does. Mention availability for a 2027 internship called 'stage PFA' (never write PFE) and that the CV is attached to the email. "
               "Start directly with the greeting; no subject line.")


def draft_spontaneous(llm, profile: str, job: Job) -> str:
    return proofread(llm, llm.complete(SPONTANEOUS, f"PROFILE:\n{profile}\n\nCOMPANY: {job.company}, {job.location}\n{job.description}"))
