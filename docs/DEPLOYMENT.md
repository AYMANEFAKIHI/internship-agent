# Deployment guide
1. Local: `python3.12 -m venv .venv && . .venv/bin/activate && pip install -e ".[dev]" && pytest`, then `agent daily`, `agent pending`.
2. Supabase: use the **Session pooler** URL (IPv4) from Connect for GitHub Actions; the direct host is IPv6-only. Run `agent daily` once
   from a machine that reaches the DB: it creates the tables.
3. GitHub: private repo. Secrets: `GEMINI_API_KEY`, `GROQ_API_KEY`, `DATABASE_URL`. Keep `DRY_RUN=true` until you trust the output.
4. Dashboard: `cd dashboard && npm install`; env `DATABASE_URL`, `DASHBOARD_PASSWORD`; deploy to Vercel (free) or run `npm run dev`.
5. Real sending: add `GMAIL_ADDRESS`, `GMAIL_APP_PASSWORD`, set `DRY_RUN=false`, approve a single application and run `agent send`.

# Status matrix
| Area | Implemented | Tested | Production-verified |
|---|---|---|---|
| Sources (Greenhouse, Lever) | yes | unit (mock HTTP) + live fetch | **yes** (green Actions run) |
| Remotive | yes | unit | no (0 live results in test) |
| LLM scoring + letter (Gemini/Groq) | yes | live calls OK | **yes** (green Actions run) |
| State machine, dedup, idempotent send, daily cap | yes | unit | no |
| SQLite store | yes | unit + e2e | n/a |
| Postgres/Supabase store | yes | live run via Session pooler | **yes** (tables created, jobs stored) |
| Gmail SMTP sending | yes | not tested | no |
| Dashboard | yes | builds | no (needs real DB) |
| GitHub Actions workflow | yes | manual run #1 green (1m35s, dry-run) | **yes** (manual); scheduled run not yet seen |
| Telegram, response tracking, CV tailoring to PDF | not done | - | - |
