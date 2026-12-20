from agent.models import Job


LETTER = ("Dear hiring team,\n\nI am a fourth-year computer engineering student at EMSI Rabat and I am writing to apply for the "
          "internship at Acme. I built a document tracking platform with Python and React during a PFA internship in 2026, and I would "
          "like to bring the same rigour to your engineering team while learning from your engineers and contributing to real projects "
          "from the first week. I work well with others, I document what I build and I enjoy turning a rough request into a reliable "
          "tool that people actually use every day. I am available for an interview whenever suits you, in person or remotely, and I "
          "would be glad to discuss how I can help your team. Thank you for your time and consideration.\n\nAymane Fakihi")


class MockLLM:
    def complete(self, system: str, prompt: str) -> str:
        return "75" if "Rate 0-100" in system else LETTER


class MockJobSource:
    name = "mock"
    def fetch(self) -> list[Job]:
        return [Job(source="mock", external_id="1", title="Data Science Intern",
                    company="Acme", url="https://example.com/1")]


class MockMail:
    sent: list[tuple] = []
    def send(self, to, subject, body, attachments):
        self.sent.append((to, subject))
