# Phase 0 - Discovery and Provider Selection

Status: PROPOSAL, no code written, no credentials requested.
Date: 2026-12-20. Prices checked on vendor pages/docs on this date; items marked (verify) come from third-party sources or memory and must be re-checked before we depend on them.

## 1. Understanding of the product

A personal, daily-running recruitment pipeline for one candidate (4th-year SE student, Rabat). It finds internships/PFE, scores them against the REAL profile, researches the employer, writes a tailored CV (EN/FR, PDF+DOCX), cover letter and email, and applies only through permitted channels. Quality over volume; every external action is logged, idempotent and gated by a 3-level permission system (auto / human approval / forbidden). GitHub Actions orchestrates; PostgreSQL holds all durable state; a Next.js dashboard is the control panel.

Key honesty points:
- LinkedIn and Indeed forbid bots and auto-apply (LinkedIn User Agreement s.8.2). They are OUT for scraping and auto-apply. They can only be used through your own job-alert emails (see 4).
- Most ATS portals (Greenhouse, Lever...) only accept programmatic applications from the employer's own key, not from candidates. "Real submission" will mostly mean direct email to a published recruiter address, plus assisted/approved portal submissions where terms allow.
- Free LLM tiers (Gemini free, Groq free) may use your data for training / have low limits. Your CV is personal data: free tier = acceptable for scoring public job text, NOT for CV/cover-letter generation (verify per provider).

## 2. Architecture

```
GitHub Actions (cron 07:00 UTC, workflow_dispatch, concurrency lock)
  -> CLI entrypoint (python -m agent run <stage>)
     Discovery adapters (one per source, isolated failures)
        -> Normalizer (deterministic) -> Dedup (deterministic)
        -> Matching (hard-eligibility rules first, then LLM semantic score, weighted formula in config)
        -> Company research (search API + fetch + LLM, facts vs interpretation separated)
        -> Safety check (scam / domain / injection filters)
        -> CV tailoring + Cover letter + Email (LLM, then deterministic fact-check against master CV)
        -> Approval gate (Level 1 auto / Level 2 dashboard approval / Level 3 forbidden)
        -> Execution (email sender, Playwright only on allowed portals, dry-run default)
        -> Tracking (state machine + audit log) -> Reporting (daily email/Telegram)
PostgreSQL (Supabase or Neon)  <->  Next.js dashboard (Vercel) with auth + server-side authz
```

Principles: deterministic Python for parsing, dedup, score arithmetic, DB writes, state transitions; LLM only for semantic matching, research synthesis, writing. All external text is untrusted data, wrapped and never concatenated into system prompts. Provider abstraction (LLMProvider, SearchProvider, MailProvider, Notifier, JobSource interfaces) with mock implementations. Dry-run is the default; real sending needs explicit config flag AND per-application state READY_TO_SUBMIT.

## 3. LLM providers (USD per 1M tokens)

| Provider / model | Input / Output | Free tier | Notes |
|---|---|---|---|
| Anthropic Claude Haiku 5.5 | 0.10 / 0.50 (prompts <=100K; 0.50 / 2.50 above) | No | Cheapest credible paid option; strong at structured JSON. API is billed separately from a Claude subscription. |
| Anthropic Claude Sonnet 5.5 | 2 / 10 (batch half) | No | Best for CV / cover letter writing quality. |
| Anthropic Opus 5.5 | 4 / 20 | No | Not needed. |
| Google Gemini (Flash family) | Paid tier priced per model (e.g. 3.8 Flash 0.375 / 1.875 in a listing) | Yes, generous but free tier content is used to improve Google products | Good free option for scoring PUBLIC job text. Model names/prices change often: pin and verify. |
| Groq (open models: Llama etc.) | pay per token on Developer tier | Yes, no card, rate-limited (429 not charges) | Very fast, free tier limits vary per model and are shown in your console. Open models write weaker French/English letters. |
| Others (OpenRouter, Mistral) | varies | varies | Mistral is strong in French; optional fallback (verify). |

Recommendation: Haiku 5.5 (or Gemini Flash free) for scoring/research, Sonnet 5.5 for documents, Groq as automatic fallback. All behind one interface.

## 4. Job discovery methods

| Source | Access | Cost | Limits / terms | Verdict |
|---|---|---|---|---|
| Greenhouse / Lever / Ashby public boards | Official keyless JSON per company slug | Free | Lever asks ~1 req/s; read-only | YES, via a company watchlist (we build and grow it) |
| Remotive | Public API, no key | Free | Max ~4 fetches/day, 2 req/min, 24h delay, mandatory attribution link | YES (remote) |
| RemoteOK | Public API | Free | Attribution + link back required | YES (remote) |
| We Work Remotely, Arbeitnow, Himalayas, Jobicy | Public feeds/APIs | Free | Each has attribution/rate terms (verify each) | OPTIONAL |
| Jooble | Free API key by request form, 60+ countries | Free | Per-key limits; third parties report a small lifetime quota and snippet-only descriptions (verify) | TRY: confirm Morocco coverage |
| Adzuna | Free key (app_id/app_key) | Free, ~1,000 calls/month per third party (verify) | Morocco is NOT in its country list (about 19: FR, ES, DE, NL, UK...) | OPTIONAL for Europe |
| Tavily search | API | 1,000 credits/month free; PAYG 0.008/credit; Project 30 USD / 4,000 credits | 1 credit per basic search | YES: find career pages, company research |
| Exa search | API | 20 USD signup credit + 10 USD/month free (no card) ; search 7 USD / 1,000 | Pay-as-you-go | OPTIONAL (semantic search alternative to Tavily) |
| SerpAPI (Google Jobs) | API | 250 searches/month free; 25 USD = 1,000 | Good coverage of aggregated jobs incl. Morocco | OPTIONAL, paid configs |
| LinkedIn, Indeed | No usable official API for this | - | Bots/automation prohibited | NO scraping, NO auto-apply |
| Rekrute, Emploi.ma, Welcome to the Jungle, Wellfound | No known public API | - | ToS/robots must be read before any access (verify) | Use your own job-alert emails parsed from your inbox (gmail.readonly), or manual paste/import in the dashboard |
| University / lab / company career pages | Public HTML | Free | Respect robots.txt, rate-limit | YES, only where allowed |

## 5. Estimated monthly operating cost (my estimates)

Assumed load: ~150 postings scored/day, ~15 company researches/day, up to 10 application packages/day. About 18M input + 4M output tokens/month for scoring/research (cheap model) plus about 1.8M in / 0.9M out for documents (quality model). Real usage will be measured by the cost tracker.

| Config | Stack | Approx. monthly |
|---|---|---|
| Completely free | Gemini free or Groq free for scoring; Tavily free; ATS/Remotive/RemoteOK feeds; Supabase free (keepalive job); GitHub Actions in a private repo (free minutes, verify); Gmail SMTP | 0 USD. Trade-offs: rate limits, weaker writing, free-tier data use, Supabase pauses after 1 week of inactivity |
| Low-cost (recommended) | Haiku 5.5 for scoring/research (~4 USD) + Sonnet 5.5 for documents (~13 USD); Tavily free; Supabase free; Gmail | ~15-20 USD, with a hard budget cap (e.g. 25 USD) enforced in code |
| Premium | Sonnet 5.5 for everything (~75 USD) + Tavily Project 30 + SerpAPI Developer 75 + Supabase Pro 25 | ~200 USD |

## 6. Database and email

Database: PostgreSQL is mandatory. Recommend Supabase free (500 MB is plenty; Auth for the dashboard; matches your stack). Known catch: free projects pause after about a week of low activity; the daily run counts as activity, plus a health-check workflow. Fallback: Neon or any Postgres. Migrations: Alembic.

Email sending (your own mailbox gives the best deliverability):
- Option A: Gmail SMTP with an app password (needs 2-step verification). Simplest, no token expiry. Consumer limit about 500 messages/day.
- Option B: Gmail API with OAuth. Sending limits are the same; in "Testing" mode refresh tokens expire after 7 days, so the OAuth app must be set to "In production" (unverified personal app shows a warning screen). Needed only if we also read job-alert emails.
- Notifications (daily report): email via same mailbox or Resend/Brevo free tier (verify limits); Telegram Bot API is free and optional.

## 7. Technical risks and platform restrictions

1. Platform terms: no LinkedIn/Indeed automation; portals with CAPTCHA/login are never automated. Mitigation: adapters declare `automation_allowed`; default false.
2. Few candidate-facing application APIs: real submissions mostly via email; portal applications become "prepare + approval + you click submit" unless terms permit.
3. Hallucinated qualifications: mitigated by a deterministic fact-check of every generated document against the master CV, plus a banned-claims list.
4. Prompt injection from job posts/websites: untrusted-content wrapper, no tool access from content, output schema validation, domain allowlists.
5. Scam postings: heuristics (payment requests, free-mail recruiters, mismatched domains) -> Level 3 block.
6. Email reputation: cold emails can be marked as spam; keep limits low (default 10/day), personalised text, reply-to your real address.
7. Free-tier fragility: rate limits, pausing, changing prices. Mitigation: provider abstraction + budget cap + health checks.
8. Data protection: your CV and personal data; private repo, secrets in GitHub Secrets, retention policy, no sensitive data in logs. Check Morocco's Law 09-08 / GDPR when applying to EU companies (verify).
9. GitHub Actions: scheduled runs can be delayed; 7+ minute jobs fine; scheduled workflows in public repos get disabled after inactivity. Use a private repo.
10. Candidate data inconsistencies: the spec mentions Honoris United Universities and EMSI; the master CV decides.

## 8. Recommended stack

Python 3.12, Pydantic v2, SQLAlchemy 2 + Alembic, httpx (async), tenacity, structlog, Playwright (only allowed portals), python-docx + WeasyPrint/ReportLab for PDF, Jinja2 templates, pytest + respx/vcr. Next.js 15 + TypeScript + Tailwind + shadcn/ui, Supabase Auth, Vercel. GitHub Actions. Providers behind interfaces.

## 9. Roadmap and acceptance criteria

- Phase 1 Architecture: repo skeleton, models, agent contracts, security doc. Accept: schema migrates on empty DB, contracts validated by tests, `docs/ARCHITECTURE.md` and `.env.example` present.
- Phase 2 Core engine: profile import from master CV (user-verified), normalizer, DB, dedup, matching with configurable weights, provider layer + mocks. Accept: sample jobs produce explained scores; hard eligibility failure overrides score; dedup tests pass.
- Phase 3 AI agents: discovery adapters (>=3 working sources), company research, CV/letter/email generation with fact-check. Accept: PDF+DOCX generated in EN and FR; zero unsupported claims on test set.
- Phase 4 Application automation: approval workflow, email sender (dry-run + real), state machine, idempotency, evidence log. Accept: retry never duplicates; submitted only on confirmed send.
- Phase 5 GitHub automation: workflows, schedule, concurrency, cost tracking, reports. Accept: dry-run runs green on schedule.
- Phase 6 Dashboard: auth, opportunities, approvals, previews, settings, logs, spend. Accept: all listed views work against a real DB.
- Phase 7 Testing and deployment: unit/integration/e2e, security review, deployment guide, one supervised real submission. Accept: criteria in section 17 of the spec, with "implemented / tested / production-verified" clearly separated.

## 10. Decisions needed before Phase 1

1. LLM: Low-cost (Haiku 5.5 + Sonnet 5.5), Free (Gemini/Groq), or Premium?
2. Discovery/search: Tavily only (free), plus Exa or SerpAPI?
3. Database: Supabase free (recommended) or Neon?
4. Email: Gmail SMTP app password (simple) or Gmail API OAuth (also reads job-alert emails)?
5. Notifications: email only, or email + Telegram?
6. Repo visibility: private (recommended).
7. Monthly budget cap (default proposal 25 USD) and daily application cap (default 10).
8. Your master CV (PDF/DOCX) and confirmation of profile facts: schools, dates, skills to include.
9. Which Moroccan sources do you want via your own job-alert emails (Rekrute, Emploi.ma, LinkedIn, Indeed...)?
10. Autonomy at launch: approval required for every email for the first N applications (recommended N = 20), then auto?
