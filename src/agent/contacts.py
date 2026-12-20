"""Targeted spontaneous applications from a local company directory CSV (never committed to git)."""
import csv
import hashlib
import json
import re
from pathlib import Path

from agent.models import Job

EMAIL_OK = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")


def select(rows: list[dict], cfg: dict, limit: int = 30) -> list[dict]:
    comp, role = re.compile(cfg["company_regex"], re.I), re.compile(cfg["role_regex"], re.I)
    excl = re.compile(cfg["exclude_company_regex"], re.I)
    cities = set(cfg["cities"])
    best: dict[str, tuple[int, dict]] = {}
    for r in rows:
        email, name = r["email"].strip(), r["company_name"].strip()
        if not EMAIL_OK.match(email) or r["city"].strip().lower() not in cities or excl.search(name):
            continue
        # skip rows where the company cell is polluted with a person's name/phone (bad data)
        if re.search(r"\d{4}|\bM\.|\bMme\b|\bMlle\b", name):
            continue
        is_target = bool(comp.search(name))
        role_hit = bool(role.search(r.get("role", "")))
        if not (is_target or (r["is_hr"] == "true" and role_hit)):
            continue
        score = 2 * is_target + 2 * role_hit + (r["is_hr"] == "true")
        key = name.lower()
        if key not in best or score > best[key][0]:
            best[key] = (score, r)
    ranked = sorted(best.values(), key=lambda x: -x[0])
    return [r for _, r in ranked[:limit]]


def load(path: str | Path) -> list[dict]:
    with open(path, encoding="utf-8", errors="ignore", newline="") as f:
        return list(csv.DictReader(f))


def to_job(r: dict) -> Job:
    key = hashlib.sha1(r["email"].strip().lower().encode()).hexdigest()[:10]
    return Job(source="contacts", external_id=key, title="Candidature spontanée (stage)", company=r["company_name"].strip(),
               location=r["city"].strip(), url="", contact_email=r["email"].strip(),
               description=f"Entreprise: {r['company_name'].strip()} ({r['city'].strip()}). Contact: {r.get('role','') or 'direction / RH'}.")


def load_cfg(path: str | Path = "config/targets.json") -> dict:
    return json.loads(Path(path).read_text())
