from agent.models import Job


class MockLLM:
    def complete(self, system: str, prompt: str) -> str:
        return "75"


class MockJobSource:
    name = "mock"
    def fetch(self) -> list[Job]:
        return [Job(source="mock", external_id="1", title="Data Science Intern",
                    company="Acme", url="https://example.com/1")]


class MockMail:
    sent: list[tuple] = []
    def send(self, to, subject, body, attachments):
        self.sent.append((to, subject))
