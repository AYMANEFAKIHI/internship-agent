import httpx
from agent.enrich import enrich, find_email, page_text
from agent.models import Job

HTML = '<html><script>x@y.com</script><p>Envoyez votre CV a rh@acme-maroc.ma ou info@rekrute.com. Stage 6 mois.</p></html>'


def job(src="rekrute"):
    return Job(source=src, external_id="1", title="Stage dev", company="", url="https://x/1")


def test_find_email_ignores_board_and_scripts():
    assert find_email(page_text(HTML)) == "rh@acme-maroc.ma"
    assert find_email("contact noreply@acme.com") is None


def test_enrich_only_mail_alert_jobs():
    c = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, text=HTML)))
    j = enrich(job(), c)
    assert j.contact_email == "rh@acme-maroc.ma" and "Stage 6 mois" in j.description
    assert enrich(job("greenhouse:x"), c).contact_email is None
    bad = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    assert enrich(job(), bad).description == ""
