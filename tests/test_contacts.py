from agent.contacts import select, to_job

CFG = {"cities": ["rabat", "casablanca"], "company_regex": "soft|tech|consult", "role_regex": "informat|rh",
       "exclude_company_regex": "wiring", "max_per_company": 1}


def row(name, city="Rabat", email="a@b.ma", role="", hr="false"):
    return dict(company_name=name, city=city, email=email, role=role, is_hr=hr)


def test_select_filters():
    rows = [row("ACME SOFT"), row("ACME SOFT", email="c@d.ma", role="RH", hr="true"), row("LEONI WIRING TECH"),
            row("SOFT LAB", city="Agadir"), row("PLAIN TRADING"), row("NEMOTEK TECH M. ALI 0530 12 34", ), row("DATA TECH", email="")]
    out = select(rows, CFG)
    assert [r["company_name"] for r in out] == ["ACME SOFT"] and out[0]["email"] == "c@d.ma"   # best contact per company


def test_job_is_deterministic():
    assert to_job(row("X"))["dedup_key"] if False else to_job(row("X")).dedup_key == to_job(row("X")).dedup_key
