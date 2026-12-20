from pathlib import Path
from docx import Document
from agent.models import Job

SYSTEM = ("You write concise, honest cover letters for internship applications. Use ONLY facts present in the "
          "candidate profile; never invent experience. 150-200 words, professional, specific to the role.")


def draft_letter(llm, profile: str, job: Job) -> str:
    return llm.complete(SYSTEM, f"PROFILE:\n{profile}\n\nJOB: {job.title} at {job.company}\n{job.description[:3000]}")


def write_docx(text: str, path: str | Path) -> Path:
    doc = Document()
    for para in text.split("\n\n"):
        doc.add_paragraph(para.strip())
    doc.save(str(path))
    return Path(path)
