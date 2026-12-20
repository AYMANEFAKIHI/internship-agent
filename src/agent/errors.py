"""Error text that is safe to store and display (no URLs, credentials, addresses, SQL or parameters)."""
import re

_PATTERNS = [
    (re.compile(r"[a-z][a-z0-9+.-]*://\S+", re.I), "<url>"),
    (re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+"), "<email>"),
    (re.compile(r"(?i)(password|passwd|pwd|token|secret|api[_-]?key|authorization)\s*[=:]\s*\S+"), r"\1=<redacted>"),
    (re.compile(r"\b[A-Za-z0-9_\-]{32,}\b"), "<redacted>"),
]


def safe_error(e: BaseException, limit: int = 200) -> str:
    """Class name plus a scrubbed, truncated message. SQLAlchemy errors keep only the driver error class:
    their str() embeds the SQL statement and bound parameters (which can contain letters and addresses)."""
    name = type(e).__name__
    orig = getattr(e, "orig", None)
    if orig is not None:  # sqlalchemy.exc.DBAPIError
        return f"{name}({type(orig).__name__})"
    msg = str(e)
    for rx, repl in _PATTERNS:
        msg = rx.sub(repl, msg)
    msg = re.sub(r"\s+", " ", msg).strip()
    return f"{name}: {msg}"[:limit]
