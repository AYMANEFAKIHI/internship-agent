import re
import httpx


class GeminiLLM:
    def __init__(self, api_key: str, model: str = "gemini-flash-lite-latest", client=None):
        self.key, self.model = api_key, model
        self.client = client or httpx.Client(timeout=25)
    def complete(self, system: str, prompt: str) -> str:
        r = self.client.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent",
            headers={"x-goog-api-key": self.key},
            json={"systemInstruction": {"parts": [{"text": system}]},
                  "contents": [{"parts": [{"text": prompt}]}]})
        r.raise_for_status()
        return r.json()["candidates"][0]["content"]["parts"][0]["text"]


class GroqLLM:
    def __init__(self, api_key: str, model: str = "openai/gpt-oss-20b", client=None):
        self.key, self.model = api_key, model
        self.client = client or httpx.Client(timeout=25)
    def complete(self, system: str, prompt: str) -> str:
        r = self.client.post("https://api.groq.com/openai/v1/chat/completions",
                             headers={"Authorization": f"Bearer {self.key}"},
                             json={"model": self.model, "messages": [
                                 {"role": "system", "content": system}, {"role": "user", "content": prompt}]})
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"]


def _why(e: Exception) -> str:
    """Safe, short reason: HTTP status or exception class. Never the URL (it can carry a key) nor the response body."""
    resp = getattr(e, "response", None)
    return f"HTTP {resp.status_code}" if resp is not None else type(e).__name__


class FallbackLLM:
    """Try providers in order (free tiers rate-limit with 429). On failure the error says which provider failed and why
    (status code only), so quota (429) can be told apart from a bad key (400/401/403) or an outage (5xx)."""
    def __init__(self, *providers):
        self.providers = providers

    def complete(self, system, prompt):
        why = []
        for p in self.providers:
            try:
                return p.complete(system, prompt)
            except Exception as e:  # noqa: BLE001
                why.append(f"{type(p).__name__.replace('LLM', '').lower()}={_why(e)}")
        raise RuntimeError("all LLM providers failed: " + ", ".join(why))


def parse_score(text: str) -> int:
    m = re.search(r"\d{1,3}", text)
    return min(100, int(m.group())) if m else 0
