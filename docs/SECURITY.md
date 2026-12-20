# Security rules
- Secrets only in `.env` (gitignored) locally and GitHub Secrets in CI. Never in code, logs, commits or chat.
- `DRY_RUN=true` by default. Nothing is sent without explicit human approval (level 1).
- No scraping of LinkedIn/Indeed, no CAPTCHA bypass, no auto-apply on portals that forbid bots.
- Duplicate prevention by `source:external_id`; strict state machine in `models.py`.
