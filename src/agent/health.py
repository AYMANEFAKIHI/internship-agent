"""Run health: a run is OK only if the work it was supposed to do actually happened."""
OK, DEGRADED, FAILED = "ok", "degraded", "failed"


def source_stats(sources) -> dict:
    att = sum(getattr(s, "attempts", 0) for s in sources)
    err = sum(getattr(s, "errors", 0) for s in sources)
    return {"source_attempts": att, "source_errors": err}


def evaluate(stats: dict) -> tuple[str, str]:
    """Return (status, reason). FAILED must make the process exit non-zero."""
    att, err = stats.get("source_attempts", 0), stats.get("source_errors", 0)
    if att and err == att:
        return FAILED, f"all {att} source requests failed"
    if stats.get("llm_errors", 0) and stats.get("scored", 0) == 0:
        return FAILED, "LLM unavailable (quota or outage): nothing was scored"
    if stats.get("llm_errors", 0):
        return DEGRADED, "LLM failed mid-run; remaining offers wait for the next run"
    if att and err * 2 > att:
        return DEGRADED, f"{err}/{att} source requests failed"
    return OK, ""
