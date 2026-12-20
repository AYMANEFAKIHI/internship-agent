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


class FallbackLLM:
    """Try providers in order (free tiers rate-limit with 429)."""
    def __init__(self, *providers):
        self.providers = providers
    def complete(self, system, prompt):
        err = None
        for p in self.providers:
            try:
                return p.complete(system, prompt)
            except Exception as e:  # noqa: BLE001
                err = e
        raise RuntimeError(f"all LLM providers failed: {type(err).__name__}")


def parse_score(text: str) -> int:
    m = re.search(r"\d{1,3}", text)
    return min(100, int(m.group())) if m else 0
