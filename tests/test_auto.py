from agent.config import Settings
from agent.models import AppStatus, Job
from agent.pipeline import run
from agent.providers.mock import MockLLM, MockMail


class Src:
    name = "s"
    def __init__(self, email): self.email = email
    def fetch(self): return [Job(source="s", external_id="1", title="Software Developer Intern", company="Acme", url="u", contact_email=self.email)]


class High(MockLLM):
    def complete(self, system, prompt): return "95" if "Rate 0-100" in system else super().complete(system, prompt)


def test_auto_approve_needs_opt_in_email_and_budget():
    off = run(Settings(), [Src("a@b.ma")], High(), MockMail(), set(), auto_ok=3)
    assert off[0].status == AppStatus.PENDING_APPROVAL              # min_score 0 -> disabled
    on = Settings(auto_send_min_score=90)
    assert run(on, [Src("a@b.ma")], High(), MockMail(), set(), auto_ok=3)[0].status == AppStatus.APPROVED
    assert run(on, [Src(None)], High(), MockMail(), set(), auto_ok=3)[0].status == AppStatus.PENDING_APPROVAL
    assert run(on, [Src("a@b.ma")], High(), MockMail(), set(), auto_ok=0)[0].status == AppStatus.PENDING_APPROVAL
