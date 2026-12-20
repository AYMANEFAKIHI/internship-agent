from typing import Protocol
from agent.models import Job


class LLMProvider(Protocol):
    def complete(self, system: str, prompt: str) -> str: ...


class JobSource(Protocol):
    name: str
    def fetch(self) -> list[Job]: ...


class SearchProvider(Protocol):
    def search(self, query: str, limit: int = 5) -> list[dict]: ...


class MailProvider(Protocol):
    def send(self, to: str, subject: str, body: str, attachments: list[str]) -> None: ...


class Notifier(Protocol):
    def notify(self, message: str) -> None: ...
