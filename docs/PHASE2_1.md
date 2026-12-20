# Phase 2.1 — remediation + daily report

Nothing here was pushed, deployed, written to production, or sent to a third party. Branch: `phase2.1` (local).

## Production deployment (in this order, you run them)
1. Review `docs/remediation_75.sql`, then run it in the Supabase SQL editor (transactional, aborts unless exactly 20 rows match, logs one event per row, leaves the 6 portal offers untouched).
2. Merge/push `phase2.1`. In GitHub: Settings > Secrets > Actions, add `REPORT_RECIPIENT` only if you want to set it (must equal `GMAIL_ADDRESS`; empty = `GMAIL_ADDRESS`).
3. `agent migrate` (the workflows now run it first; it adds migration v4 = `report_deliveries`). Local: `agent migrate`.
4. Local `.env`: `LLM_PROVIDER=gemini` (the mock is now refused when `DATABASE_URL` is not sqlite).
5. Check the Vercel build of the pushed commit (Root Directory = `dashboard`), then `npx vercel@latest deploy --prod` from `dashboard/` if needed.
6. Dry check of the report, no mail: `agent report preview` then open `data/report_preview.html`.
7. Activate: the `daily-report` workflow is scheduled at 19:05 and 20:05 UTC; first manual test: Actions > daily-report > Run workflow (leave date empty is gated by `--after 20:00`, so give today's date to force a send now).
8. When the quota is back: `agent redraft` regenerates the 20 emptied drafts; each must pass validation before reaching `pending_approval`.

## Duplicate prevention (report)
report id = date + recipient hash; claim by conditional INSERT/UPDATE; attempt counter written before SMTP; deterministic Message-ID and `X-Agent-Report-Id`. Honest limit: crash after SMTP accepted but before `sent` is recorded -> row stays `sending`; after 15 min the next run looks for the Message-ID in Gmail Sent (read-only IMAP): found = marked sent, absent = resent, unreadable = `needs_review` and no automatic resend (`agent report send --force` is your decision).

## Not verified against real services
Real PostgreSQL concurrency (advisory lock) — embedded Postgres could not start in the sandbox; SQLite concurrency is tested. Real SMTP/IMAP, Vercel build, GitHub Actions run, and the tzdata offset of the runner are unverified here.

## Hands-off sending (review once, send automatically)
You review and approve in the dashboard in one sitting (only validated letters can be approved; "Approuver" on a score threshold approves the whole validated batch). The `send-approved` workflow then sends them by itself, at most 5 per day, re-validating each letter right before sending, even while you are studying. It is a dry run until you create the repository variable `SEND_ENABLED=true`; remove it to stop. Approval stays a human act: nothing is approved automatically. Each evening's report shows how many approved applications are waiting.
