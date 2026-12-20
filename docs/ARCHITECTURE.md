# Architecture
GitHub Actions (daily 07:00 UTC) -> `agent daily` -> sources (Greenhouse/Lever/Remotive) -> keyword filter -> dedup
(`source:external_id`) -> LLM score (Gemini, Groq fallback) -> below `MIN_SCORE`: rejected; else cover-letter draft ->
`pending_approval`. A human approves in the dashboard (or `agent approve KEY`); `agent send` emails approved items that have a
contact address (dry-run by default, daily cap, idempotent), otherwise the dashboard shows the link for a manual apply.

State machine: discovered -> scored -> drafted -> pending_approval -> approved -> sent | failed (failed -> approved by a human).
Every transition and LLM call is logged in the append-only `events` table (evidence log).
Storage: SQLAlchemy; SQLite locally, Postgres (Supabase) via `DATABASE_URL`. Dashboard: Next.js 15 reading the same DB.
